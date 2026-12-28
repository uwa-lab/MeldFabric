"""Command-line entry point using the same lifecycle as ``AgentKit.run``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from meldfabric._version import __version__
from meldfabric.app import AgentKit
from meldfabric.config.documents import DEFAULT_ENCRYPTION_KEY_ENV
from meldfabric.config.repository import DEFAULT_ADMIN_KEY_ENV
from meldfabric.errors import AgentKitError, format_error_message
from meldfabric.registrations import catalog

_KIT_OPTIONS = (
    "system_db",
    "agent_db",
    "state_dir",
    "encryption_key",
    "encryption_key_env",
    "debug",
    "database_options",
    "capability_registry_path",
    "identity_resolver_path",
)
_RUN_OPTIONS = (
    "host",
    "port",
    "workers",
    "management_path",
    "management_enabled",
    "admin_key",
    "admin_key_env",
)


def _json_object(value: str) -> dict[str, Any]:
    try:
        result = json.loads(value)
    except json.JSONDecodeError as exc:
        raise argparse.ArgumentTypeError(f"invalid JSON: {exc.msg}") from exc
    if not isinstance(result, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meldfabric", description="MeldFabric HTTP service")
    parser.add_argument("--version", action="version", version=f"MeldFabric {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser(
        "serve",
        help="start the HTTP service",
        description="Import capability modules, create AgentKit and start its HTTP service.",
        argument_default=argparse.SUPPRESS,
    )
    serve.add_argument(
        "--load",
        action="append",
        default=[],
        metavar="MODULE",
        help="import a capability module; repeat for multiple modules (no directory scanning)",
    )
    serve.add_argument(
        "--app-dir",
        type=Path,
        default=Path.cwd(),
        metavar="PATH",
        help="Python module search directory; defaults to the current directory",
    )
    workspace = serve.add_argument_group("AgentKit initialization")
    workspace.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        help="print detailed runtime logs to the terminal (default: enabled)",
    )
    workspace.add_argument("--system-db", metavar="URL", help="system database connection URL")
    workspace.add_argument(
        "--agent-db", metavar="URL", help="default Agent database connection URL"
    )
    workspace.add_argument("--state-dir", type=Path, metavar="PATH", help="workspace directory")
    workspace.add_argument(
        "--encryption-key",
        help="workspace credential encryption key; prefer --encryption-key-env",
    )
    workspace.add_argument(
        "--encryption-key-env",
        metavar="NAME",
        help=f"encryption key environment variable (default: {DEFAULT_ENCRYPTION_KEY_ENV})",
    )
    workspace.add_argument(
        "--database-options",
        type=_json_object,
        metavar="JSON",
        help=(
            "system database options, e.g. '{\"pool_size\": 5}'. Pool settings also apply "
            "to the default Agent database, independently per worker and database"
        ),
    )
    workspace.add_argument(
        "--capability-registry",
        "--capability-registry-path",
        dest="capability_registry_path",
        metavar="MODULE:ATTRIBUTE",
        help="capability registry instance or zero-argument factory",
    )
    workspace.add_argument(
        "--identity-resolver",
        "--identity-resolver-path",
        dest="identity_resolver_path",
        metavar="MODULE:ATTRIBUTE",
        help="identity resolver instance or zero-argument factory",
    )
    http = serve.add_argument_group("AgentKit.run settings")
    http.add_argument("--host", help="HTTP listen address")
    http.add_argument("--port", type=int, help="HTTP listen port")
    http.add_argument("--workers", type=int, help="HTTP worker process count")
    http.add_argument("--management-path", help="management URL prefix")
    http.add_argument(
        "--management-enabled",
        "--management",
        dest="management_enabled",
        action=argparse.BooleanOptionalAction,
        help="enable or disable management for this launch",
    )
    http.add_argument(
        "--admin-key", help="initial administrator key; prefer an environment variable"
    )
    http.add_argument(
        "--admin-key-env",
        metavar="NAME",
        help=f"administrator key environment variable (default: {DEFAULT_ADMIN_KEY_ENV})",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Start the service; omitted options retain their Python API semantics."""

    parser = _parser()
    arguments = parser.parse_args(argv)
    options = vars(arguments)
    sys.path.insert(0, str(arguments.app_dir.resolve()))
    try:
        catalog.load_modules(arguments.load)
        kit = AgentKit(**{key: options[key] for key in _KIT_OPTIONS if key in options})
        kit.run(**{key: options[key] for key in _RUN_OPTIONS if key in options})
    except AgentKitError as exc:
        parser.exit(1, f"Error [{exc.code}]: {format_error_message(exc.message, exc.details)}\n")
    except ValidationError as exc:
        message = format_error_message("Invalid startup settings", {"errors": exc.errors()})
        parser.exit(1, f"Error: {message}\n")
    return 0
