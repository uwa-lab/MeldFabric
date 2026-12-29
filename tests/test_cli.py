from __future__ import annotations

import importlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from meldfabric import AgentKit
from meldfabric.cli import main
from meldfabric.errors import ConfigurationError
from meldfabric.registrations import catalog
from meldfabric.runtime.bootstrap import agent_kit_from_environment
from meldfabric.runtime.drivers import bootstrap_environment
from tests.support.workspace import prepare_test_kit

ADMIN = {"Authorization": "Bearer cli-test-admin"}


@pytest.fixture(autouse=True)
def isolate_cli_imports(monkeypatch, isolated_registration_catalog):
    """Each CLI invocation normally owns its import state."""
    monkeypatch.setattr(sys, "path", sys.path.copy())
    yield
    for name in tuple(sys.modules):
        if name == "cli_example" or name.startswith("cli_example."):
            sys.modules.pop(name, None)


@pytest.fixture
def capability_project(tmp_path):
    root = tmp_path / "src"
    package = root / "cli_example"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "tools.py").write_text(
        "from meldfabric import register\n"
        "ENTRY_LOADED = False\n"
        "@register.tool(id='cli.echo', description='Echo input')\n"
        "def echo(value: str) -> str:\n"
        "    return value\n"
    )
    (package / "entry.py").write_text(
        "from . import tools\n"
        "tools.ENTRY_LOADED = True\n"
        "from meldfabric import register\n"
        "from meldfabric.events import BeforeInvocationEvent, BeforeToolCallEvent\n"
        "from meldfabric.interventions import Proceed\n"
        "@register.plugin(id='cli.plugin')\n"
        "class ExamplePlugin: pass\n"
        "@register.hook(id='cli.hook')\n"
        "def audit(event: BeforeInvocationEvent) -> None: pass\n"
        "@register.intervention(id='cli.policy')\n"
        "def policy(event: BeforeToolCallEvent): return Proceed()\n"
        "@register.graph_condition(id='cli.condition')\n"
        "def ready(state) -> bool: return True\n"
    )
    (package / "services.py").write_text(
        "from meldfabric.identity import ClaimedIdentityResolver\n"
        "from meldfabric.resources.capabilities import Capability, CapabilityRegistry\n"
        "class ExampleRegistry(CapabilityRegistry):\n"
        "    def __init__(self):\n"
        "        from .tools import ENTRY_LOADED\n"
        "        if not ENTRY_LOADED: raise RuntimeError('entry module was not imported')\n"
        "        super().__init__()\n"
        "        self.register_database_adapter('custom', {Capability.RELATIONAL})\n"
        "def registry(): return ExampleRegistry()\n"
        "identity = ClaimedIdentityResolver()\n"
        "def resolver(): return ClaimedIdentityResolver()\n"
        "def invalid(): return object()\n"
    )
    return root


def test_cli_omitted_options_preserve_python_defaults(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    calls = []

    class Kit:
        def __init__(self, **kwargs):
            calls.append(("initialize", kwargs))

        def run(self, **kwargs):
            calls.append(("run", kwargs))

    monkeypatch.setattr("meldfabric.cli.AgentKit", Kit)
    assert main(["serve"]) == 0
    assert calls == [("initialize", {}), ("run", {})]


def test_cli_forwards_initialization_and_run_options(tmp_path, monkeypatch) -> None:
    calls = []

    class Kit:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def run(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr("meldfabric.cli.AgentKit", Kit)
    assert (
        main(
            [
                "serve",
                "--debug",
                "--system-db",
                "sqlite:///system.db",
                "--agent-db",
                "sqlite:///agent.db",
                "--state-dir",
                str(tmp_path),
                "--encryption-key",
                "example-encryption-key",
                "--encryption-key-env",
                "CUSTOM_ENCRYPTION_KEY",
                "--database-options",
                '{"pool_size": 2}',
                "--capability-registry",
                "example:registry",
                "--identity-resolver",
                "example:identity",
                "--host",
                "0.0.0.0",
                "--port",
                "9123",
                "--workers",
                "3",
                "--management-path",
                "/console",
                "--no-management",
                "--admin-key",
                "initial-key",
                "--admin-key-env",
                "EXAMPLE_ADMIN",
            ]
        )
        == 0
    )
    assert calls == [
        {
            "debug": True,
            "system_db": "sqlite:///system.db",
            "agent_db": "sqlite:///agent.db",
            "state_dir": tmp_path,
            "encryption_key": "example-encryption-key",
            "encryption_key_env": "CUSTOM_ENCRYPTION_KEY",
            "database_options": {"pool_size": 2},
            "capability_registry_path": "example:registry",
            "identity_resolver_path": "example:identity",
        },
        {
            "host": "0.0.0.0",
            "port": 9123,
            "workers": 3,
            "management_path": "/console",
            "management_enabled": False,
            "admin_key": "initial-key",
            "admin_key_env": "EXAMPLE_ADMIN",
        },
    ]


@pytest.mark.parametrize("flag", ["--no-management", "--no-management-enabled"])
def test_cli_management_disable_aliases(tmp_path, monkeypatch, flag) -> None:
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(AgentKit, "run", lambda _self, **kwargs: calls.append(kwargs))
    assert main(["serve", flag]) == 0
    assert calls == [{"management_enabled": False}]


def test_cli_loads_all_capability_kinds_and_object_paths(
    tmp_path, monkeypatch, capability_project, capsys
) -> None:
    captured = []
    monkeypatch.setattr(AgentKit, "run", lambda self, **_kwargs: captured.append(self))
    cwd = Path.cwd()
    assert (
        main(
            [
                "serve",
                "--app-dir",
                str(capability_project),
                "--load",
                "cli_example.entry",
                "--load",
                "cli_example.tools",
                "--load",
                "cli_example.entry",
                "--state-dir",
                str(tmp_path / "state"),
                "--capability-registry",
                "cli_example.services:registry",
                "--identity-resolver",
                "cli_example.services:resolver",
            ]
        )
        == 0
    )
    kit = captured[0]
    assert Path.cwd() == cwd
    assert kit.registrations.modules()[:2] == ("cli_example.entry", "cli_example.tools")
    assert {item.kind for item in kit.registrations.definitions()} == {
        "tool",
        "plugin",
        "hook",
        "intervention",
        "graph_condition",
    }
    environment = bootstrap_environment(kit)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    rebuilt = agent_kit_from_environment()
    assert type(rebuilt.capabilities) is type(kit.capabilities)
    assert type(rebuilt.identity_resolver) is type(kit.identity_resolver)
    assert "custom" in rebuilt.capabilities.registered_database_engines()
    assert capsys.readouterr().out == ""
    kit.repository.dispose()
    rebuilt.repository.dispose()


def test_cli_keeps_saved_http_values_and_existing_admin_key(tmp_path, monkeypatch) -> None:
    original = prepare_test_kit(state_dir=tmp_path, admin_key="cli-test-admin")
    original.repository.save_http_startup_settings(
        original.config.workspace.id,
        {"host": "0.0.0.0", "port": 9211, "management_path": "/ops"},
        expected_revision=1,
    )
    original.repository.dispose()
    launches = []
    monkeypatch.setattr("uvicorn.run", lambda app, **options: launches.append((app, options)))
    assert main(["serve", "--state-dir", str(tmp_path), "--admin-key", "do-not-replace"]) == 0
    app, options = launches.pop()
    assert options == {"access_log": False, "log_config": None, "host": "0.0.0.0", "port": 9211}
    with TestClient(app) as client:
        state = client.get("/ops/system/startup-settings", headers=ADMIN).json()
        assert state["locked_fields"] == []
    assert main(["serve", "--state-dir", str(tmp_path), "--port", "9212"]) == 0
    app, options = launches.pop()
    assert options["port"] == 9212
    with TestClient(app) as client:
        state = client.get("/ops/system/startup-settings", headers=ADMIN).json()
        assert state["locked_fields"] == ["port"]
    assert main(["serve", "--state-dir", str(tmp_path)]) == 0
    app, options = launches.pop()
    assert options["port"] == 9211
    with TestClient(app) as client:
        assert client.get("/ops/config", headers=ADMIN).status_code == 200


@pytest.mark.parametrize("value", ["[]", "null", "invalid-json"])
def test_cli_rejects_invalid_json_before_creating_workspace(tmp_path, monkeypatch, value) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as error:
        main(["serve", "--database-options", value])
    assert error.value.code == 2
    assert not (tmp_path / ".meldfabric").exists()


@pytest.mark.parametrize("module", ["missing_cli_module", "cli_example/tools.py"])
def test_cli_fails_for_bad_module_before_creating_workspace(tmp_path, monkeypatch, module) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as error:
        main(["serve", "--load", module])
    assert error.value.code == 1
    assert not (tmp_path / ".meldfabric").exists()


def test_cli_reports_import_exception(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cli_example.py").write_text("raise RuntimeError('application import failed')\n")
    with pytest.raises(SystemExit):
        main(["serve", "--load", "cli_example"])
    assert "application import failed" in capsys.readouterr().err
    assert not (tmp_path / ".meldfabric").exists()


def test_cli_rejects_invalid_tool_name_before_startup(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cli_example.py").write_text(
        "from meldfabric import register\n"
        "@register.tool(name='order lookup')\n"
        "def lookup() -> str: return 'ok'\n"
    )
    monkeypatch.setattr(AgentKit, "run", lambda *_args, **_kwargs: pytest.fail("server started"))
    with pytest.raises(SystemExit) as error:
        main(["serve", "--load", "cli_example"])
    assert error.value.code == 1
    message = capsys.readouterr().err
    assert "TOOL_REGISTRATION_FAILED" in message
    assert "order lookup" in message and "cli_example:lookup" in message
    assert not (tmp_path / ".meldfabric").exists()


def test_cli_reports_invalid_startup_setting(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as error:
        main(["serve", "--port", "0"])
    assert error.value.code == 1
    assert "port: Input should be greater than or equal to 1" in capsys.readouterr().err


@pytest.mark.parametrize("attribute", ["identity", "resolver", "ClaimedIdentityResolver"])
def test_identity_paths_support_instances_classes_and_factories(
    capability_project, monkeypatch, tmp_path, attribute
) -> None:
    monkeypatch.syspath_prepend(str(capability_project))
    kit = AgentKit(
        state_dir=tmp_path / "state", identity_resolver_path=f"cli_example.services:{attribute}"
    )
    assert kit.identity_resolver.__class__.__name__ == "ClaimedIdentityResolver"
    kit.repository.dispose()


def test_capability_registry_path_is_exclusive_with_object(tmp_path) -> None:
    from meldfabric.resources import CapabilityRegistry

    with pytest.raises(ValueError, match="provide capability_registry or"):
        AgentKit(
            state_dir=tmp_path,
            capability_registry=CapabilityRegistry(),
            capability_registry_path="example:registry",
        )


@pytest.mark.parametrize("path", ["invalid-path", "cli_example.services:invalid"])
def test_invalid_object_path_fails_before_database_setup(
    capability_project, monkeypatch, tmp_path, path
) -> None:
    monkeypatch.syspath_prepend(str(capability_project))
    with pytest.raises(ConfigurationError):
        AgentKit(state_dir=tmp_path / "state", capability_registry_path=path)
    assert not (tmp_path / "state").exists()


def test_explicit_entry_import_is_retained_even_without_registrations(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "cli_example.py").write_text("VALUE = 42\n")
    assert catalog.load_modules(["cli_example", "cli_example"]) == ("cli_example",)
    assert importlib.import_module("cli_example").VALUE == 42
    assert catalog.modules() == ("cli_example",)
    assert json.loads(
        bootstrap_environment(AgentKit(state_dir=tmp_path / "state"))[
            "MELDFABRIC_BOOTSTRAP_REGISTRATION_MODULES"
        ]
    ) == ["cli_example"]


@pytest.mark.parametrize(
    ("workers", "debug", "key"),
    [(1, True, None), (2, False, "explicit-workspace-key")],
)
def test_cli_http_service_in_real_process(
    tmp_path, capability_project, workers, debug, key
) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    environment = os.environ | {
        "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
        "MELDFABRIC_CLI_TEST_ADMIN": "cli-test-admin",
        "MELDFABRIC_CLI_TEST_KEY": "cli-workspace-encryption-key",
    }
    log_path = tmp_path / "service.log"
    with log_path.open("w") as log:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "meldfabric",
                "serve",
                *([] if debug else ["--no-debug"]),
                "--app-dir",
                str(capability_project),
                "--load",
                "cli_example.entry",
                "--state-dir",
                str(tmp_path / "state"),
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--workers",
                str(workers),
                "--capability-registry",
                "cli_example.services:registry",
                "--identity-resolver",
                "cli_example.services:resolver",
                "--admin-key-env",
                "MELDFABRIC_CLI_TEST_ADMIN",
                "--encryption-key-env",
                "MELDFABRIC_CLI_TEST_KEY",
                *(["--encryption-key", key] if key else []),
            ],
            cwd=tmp_path,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + 35
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=2) as client:
                while True:
                    assert process.poll() is None, log_path.read_text()
                    try:
                        response = client.get("/admin/runtime/config-status", headers=ADMIN)
                        if response.is_success and len(response.json()["instances"]) == workers:
                            break
                    except httpx.RequestError:
                        pass
                    assert time.monotonic() < deadline, log_path.read_text()
                    time.sleep(0.1)
                tools = client.get("/admin/resources/tools", headers=ADMIN).json()["items"]
                assert any(item["id"] == "cli.echo" for item in tools)
                features = client.get("/admin/runtime/capabilities", headers=ADMIN).json()
                assert "custom" in features["database_engines"]
                assert all(
                    features["code_registrations"][kind]
                    for kind in ("tool", "plugin", "hook", "intervention", "graph_condition")
                )
                startup = client.get("/admin/system/startup-settings", headers=ADMIN).json()
                assert startup["values"]["port"] == port
                assert set(startup["locked_fields"]) == {"host", "port", "workers"}
                assert client.get("/admin").status_code == 200
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
    events = (tmp_path / "state/log/meldfabric.log").read_text()
    assert events.count("Worker ready") == workers
    assert events.count("Worker stopped") == workers
    assert "tool=1" in events and "cli-test-admin" not in events
    console = log_path.read_text()
    assert console.count("Worker ready") == (workers if debug else 0)
    assert ("[DEBUG]" in events) == debug
    assert "cli-test-admin" not in console
    assert not list((tmp_path / "state/keys").glob("*.key"))
    expected = key or environment["MELDFABRIC_CLI_TEST_KEY"]
    assert expected not in events and expected not in console
    kit = AgentKit(state_dir=tmp_path / "state", encryption_key=expected)
    with TestClient(kit.create_app(management_enabled=False)) as client:
        assert client.get("/health/live").status_code == 200
