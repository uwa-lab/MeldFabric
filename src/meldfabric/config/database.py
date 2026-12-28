"""Bootstrap connections for the MeldFabric system and Agent databases."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from meldfabric.config.structured import validate_database_options
from meldfabric.errors import ConfigurationError

ControlDatabaseEngine = Literal["sqlite", "postgresql", "mysql"]


def _parse_url(value: str) -> URL:
    try:
        return make_url(value)
    except (ArgumentError, ValueError):
        raise ConfigurationError("invalid database service URL") from None


def _engine(url: URL) -> ControlDatabaseEngine:
    scheme = url.get_backend_name().lower()
    if scheme == "postgres":
        scheme = "postgresql"
    if scheme not in {"sqlite", "postgresql", "mysql"}:
        raise ConfigurationError(
            "database must use SQLite, PostgreSQL, or MySQL",
            details={"scheme": scheme or None},
        )
    return cast(ControlDatabaseEngine, scheme)


@dataclass(frozen=True, slots=True)
class ControlDatabaseSpec:
    """Resolved coordinates for one database in a deployment."""

    engine: ControlDatabaseEngine
    url: URL
    state_dir: Path
    options: dict[str, Any]

    @classmethod
    def resolve(
        cls,
        database: str | URL | None,
        *,
        state_dir: str | Path = ".meldfabric",
        options: dict[str, Any] | None = None,
    ) -> ControlDatabaseSpec:
        root = Path(state_dir).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True)
        url = (
            database if isinstance(database, URL) else _parse_url(database or "sqlite:///system.db")
        )
        engine = _engine(url)
        if engine == "sqlite":
            if url.drivername not in {"sqlite", "sqlite+aiosqlite"} or url.host or url.username:
                raise ConfigurationError("SQLite databases must use a file URL")
            if not url.database or not url.database.strip():
                raise ConfigurationError("the database URL must include a database name")
            if url.database == ":memory:":
                raise ConfigurationError("deployment databases cannot use in-memory SQLite")
            path = (root / url.database).resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            url = url.set(database=str(path), drivername="sqlite")
        elif engine == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        else:
            url = url.set(drivername="mysql+pymysql")
        return cls(
            engine=engine,
            url=url,
            state_dir=root,
            options=validate_database_options(options or {}, engine=engine),
        )

    @property
    def sqlite_path(self) -> Path | None:
        if self.engine == "sqlite" and self.url.database is not None:
            return Path(self.url.database)
        return None

    @property
    def fingerprint(self) -> str:
        """Stable identity that never exposes credentials."""

        parsed = urlsplit(self.url.render_as_string())
        host = parsed.hostname or ""
        port = parsed.port or 0
        identity = f"{self.engine}|{host}|{port}|{parsed.path}|{parsed.query}"
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    @property
    def name(self) -> str:
        path = self.sqlite_path
        if path is not None and path.is_relative_to(self.state_dir):
            return str(path.relative_to(self.state_dir))
        return self.url.database or ""

    @property
    def service_address(self) -> str:
        if self.engine == "sqlite":
            return str(self.state_dir)
        try:
            _, defaults = self.url.get_dialect()().create_connect_args(self.url)
        except (ArgumentError, TypeError, ValueError):
            raise ConfigurationError("invalid database service endpoint") from None
        arguments = {**defaults, **self.options.get("connect_args", {})}
        socket = arguments.get("unix_socket")
        if socket:
            return f"{self.engine}://{socket}"
        host = arguments.get("host") or "localhost"
        if isinstance(host, (tuple, list)):
            host = ",".join(str(value) for value in host)
        host = str(host)
        if "/" not in host:
            host = host.rstrip(".").casefold()
        if ":" in host and "," not in host and not host.startswith("["):
            host = f"[{host}]"
        port = str(arguments.get("port") or "")
        default_port = "5432" if self.engine == "postgresql" else "3306"
        address = f"{self.engine}://{host}"
        return f"{address}:{port}" if port and port != default_port else address

    @property
    def display(self) -> str:
        path = self.sqlite_path
        if path is not None:
            return str(path)
        return f"{self.service_address}/{self.name}"


def resolve_database_service(
    system_url: str | None,
    *,
    agent_url: str | None = None,
    state_dir: str | Path,
    options: dict[str, Any] | None,
) -> tuple[ControlDatabaseSpec, ControlDatabaseSpec]:
    system_target = _parse_url(system_url if system_url is not None else "sqlite://")
    if system_target.get_backend_name() == "sqlite" and system_target.database is None:
        system_target = system_target.set(database="system.db")
    system = ControlDatabaseSpec.resolve(system_target, state_dir=state_dir, options=options)
    _validate_target(system)

    if agent_url is None:
        agent_name = "agent.db" if system.engine == "sqlite" else f"{system.name}_agent"
        agent_target = system.url.set(database=agent_name)
    else:
        agent_target = _parse_url(agent_url)
    # Explicit Agent databases may use a different driver and credentials.
    # Share only the deployment pool limits, never system connection arguments.
    agent_options = system.options
    if agent_url is not None:
        agent_options = {
            name: value
            for name, value in system.options.items()
            if name.startswith("pool_") or name == "max_overflow"
        }
    agent_storage = ControlDatabaseSpec.resolve(
        agent_target, state_dir=system.state_dir, options=agent_options
    )
    _validate_target(agent_storage, derived=agent_url is None)

    system_path, agent_path = system.sqlite_path, agent_storage.sqlite_path
    if system_path is not None and agent_path is not None:
        if system_path == agent_path or (
            system_path.exists() and agent_path.exists() and system_path.samefile(agent_path)
        ):
            raise ConfigurationError("system and Agent databases must use different files")
    elif (
        system.engine == agent_storage.engine
        and system.service_address == agent_storage.service_address
    ):
        same_name = (
            system.name.casefold() == agent_storage.name.casefold()
            if system.engine == "mysql"
            else system.name == agent_storage.name
        )
        if same_name:
            raise ConfigurationError("system and Agent databases must have different names")
    return system, agent_storage


def _validate_target(spec: ControlDatabaseSpec, *, derived: bool = False) -> None:
    target_overrides = {"database", "dbname", "db"}
    if target_overrides.intersection(spec.url.query) or target_overrides.intersection(
        spec.options.get("connect_args", {})
    ):
        raise ConfigurationError("database names must be specified in the database configuration")
    if spec.engine == "sqlite":
        return
    name = spec.url.database
    if not name or not name.strip():
        raise ConfigurationError("the database URL must include a database name")
    length, limit, unit = (
        (len(name.encode()), 63, "bytes")
        if spec.engine == "postgresql"
        else (len(name), 64, "characters")
    )
    if length > limit:
        if derived:
            raise ConfigurationError(
                "the derived Agent database name is too long, specify agent_db"
            )
        raise ConfigurationError(f"specify {spec.engine} database names of at most {limit} {unit}")
