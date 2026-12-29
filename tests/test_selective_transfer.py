"""Selection, identity conflicts and historical credentials across isolated deployments."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from meldfabric.config.models import WorkspaceConfig
from meldfabric.config.transfer.merge import build_plan
from meldfabric.config.transfer.package import PackageContents, read_package
from meldfabric.config.transfer.selection import ImportOptions, Selection
from tests.support.workspace import prepare_test_kit
from tests.test_config_transfer import edit


def workspace(**kwargs):
    return WorkspaceConfig.model_validate({"workspace": {"id": "local"}, **kwargs})


def plan(source, base, selection, choices=None):
    package = PackageContents(source, True, datetime.now(UTC), "test", {}, {})
    options = ImportOptions(selection=selection, resolutions=choices or {})
    return build_plan(package, base, options, {})


def agent(identity, name, **kwargs):
    return {"id": identity, "name": name, **kwargs}


def endpoint(identity, target):
    return {"id": identity, "name": identity, "target_ref": target}


def choice(action, target, **kwargs):
    return {"action": action, "target_id": target, **kwargs}


def test_default_is_a_logical_reference_even_in_old_generations():
    cfg = workspace(
        resources={
            "databases": [
                {
                    "id": "db_default",
                    "name": "placeholder",
                    "engine": "sqlite",
                    "use_agent_database": True,
                },
                {"id": "db_one", "name": "one", "engine": "mysql", "use_agent_database": False},
            ]
        },
        agents=[agent("a", "assistant", session_manager={"database_ref": "db_default"})],
    )
    assert [db.id for db in cfg.resources.databases] == ["db_one"]
    assert "use_agent_database" not in cfg.model_dump_json()
    assert Selection(cfg, ["a"]).ids() == {"a"}


def test_dependency_selection_handles_disabled_edges_and_opaque_json():
    source = workspace(
        resources={
            "tools": [agent("tool", "search")],
            "interventions": [
                agent("approval", "approve", kind="human_in_the_loop", tool_refs=["tool"])
            ],
            "databases": [agent("orders", "orders", engine="mysql")],
            "plugins": [agent("off", "offloader", kind="context_offloader", database_ref="orders")],
            "model_providers": [agent("p", "local", base_url="https://example.invalid")],
            "models": [{"id": "m", "model_name": "gpt", "provider_ref": "p"}],
        },
        agents=[
            agent(
                "a",
                "agent",
                model_ref="m",
                enabled=False,
                intervention_bindings=[{"intervention_ref": "approval", "enabled": False}],
                plugin_bindings=[{"plugin_ref": "off"}],
                initial_state={"agent_ref": "other"},
            ),
            agent("other", "ignored"),
        ],
    )
    assert Selection(source, ["a"]).ids() == {"tool", "approval", "off", "orders", "m", "p", "a"}


@pytest.mark.parametrize("action", ["keep", "replace", "copy"])
def test_name_collision_remaps_imported_edges_without_rewriting_local_ones(action):
    base = workspace(agents=[agent("local_a", "support")], endpoints=[endpoint("old", "local_a")])
    source = workspace(
        resources={"databases": [agent("db", "orders", engine="sqlite")]},
        agents=[
            agent(
                "remote_a",
                "support",
                description="from package",
                memory_manager={"database_ref": "db"},
            )
        ],
        endpoints=[endpoint("new", "remote_a")],
    )
    preview = plan(source, base, ["new"])
    assert not preview.candidate and preview.conflicts[0]["reason"] == "name"
    resolution = choice(action, "local_a")
    if action == "copy":
        resolution["name"] = "new support"
    result = plan(source, base, ["new"], {"remote_a": resolution})
    cfg = result.candidate
    assert cfg and cfg.endpoints[0].target_ref == "local_a"
    assert result.outcomes["remote_a"] == {
        "action": action,
        "target_id": cfg.endpoints[1].target_ref,
        "target_name": "new support" if action == "copy" else "support",
    }
    assert result.outcomes["new"]["action"] == "add"
    assert cfg.endpoints[1].target_ref == ("remote_a" if action == "copy" else "local_a")
    assert bool(cfg.resources.databases) == (action != "keep")
    assert cfg.agents[0].description == ("from package" if action == "replace" else "")
    if action == "copy":
        assert cfg.agents[1].name == "new support"
        assert cfg.agents[1].display_name is None
    if action == "keep":
        assert result.outcomes["db"] == {"action": "skipped"}
        explicit = plan(source, base, ["new", "db"], {"remote_a": resolution})
        assert explicit.candidate.resources.databases[0].id == "db"
        assert explicit.outcomes["db"]["action"] == "add"


def test_copy_remaps_graph_nodes_and_binding_ids_only():
    shared = {"resources": {"mcp_servers": [agent("mcp", "docs", url="https://test.invalid")]}}
    binding = [{"id": "binding", "mcp_ref": "mcp"}]
    base = workspace(**shared, agents=[agent("a", "assistant", mcp_bindings=binding)])
    source = workspace(
        **shared,
        agents=[
            agent(
                "a",
                "assistant",
                description="updated",
                initial_state={"agent_ref": "a"},
                mcp_bindings=binding,
            )
        ],
        orchestrations=[
            agent(
                "graph",
                "pipeline",
                kind="graph",
                nodes=[{"id": "a", "target_ref": "a"}],
                entry_points=["a"],
            )
        ],
    )
    decision = {"a": choice("copy", "a", name="assistant_2")}
    result = plan(source, base, ["graph"], decision)
    first = result.candidate
    assert first == plan(source, base, ["graph"], decision).candidate
    original, duplicate = first.agents
    assert result.outcomes["a"]["target_id"] == duplicate.id
    assert result.outcomes["mcp"]["action"] == "reuse"
    assert original.id != duplicate.id
    assert duplicate.mcp_bindings[0].id != "binding"
    assert duplicate.initial_state["agent_ref"] == "a"
    graph = first.orchestrations[0]
    assert graph.nodes[0].target_ref == duplicate.id
    assert graph.nodes[0].id == graph.primary_entry_point == "a"


def test_provider_rename_recalculates_derived_model_conflict():
    def models(prefix):
        return {
            "model_providers": [agent(prefix, "provider", base_url="https://test.invalid")],
            "models": [{"id": prefix + "_model", "model_name": "chat", "provider_ref": prefix}],
        }

    source = workspace(
        resources=models("src"), agents=[agent("a", "assistant", model_ref="src_model")]
    )
    base = workspace(resources=models("dst"))
    unresolved = plan(source, base, ["a"])
    assert len(unresolved.conflicts) == 2
    resolved = plan(source, base, ["a"], {"src": choice("copy", "dst", name="team")})
    assert len(resolved.conflicts) == 1
    assert resolved.outcomes["src_model"]["target_name"] == "team/chat"
    assert [m.name for m in resolved.candidate.resources.models] == ["provider/chat", "team/chat"]


def test_id_and_name_collide_with_two_owners_and_tools_cannot_be_cloned():
    base = workspace(
        agents=[agent("a", "one"), agent("b", "two")], resources={"tools": [agent("t", "search")]}
    )
    src = workspace(
        agents=[agent("a", "two")], resources={"tools": [agent("t", "search", description="new")]}
    )
    unresolved = plan(src, base, ["a", "t"])
    conflicts = {c["id"]: c for c in unresolved.conflicts}
    assert conflicts["a"]["reason"] == "identity_and_name"
    assert "copy" not in conflicts["t"]["actions"]
    assert plan(src, base, ["a"], {"a": choice("replace", "a")}).issues
    ready = plan(src, base, ["a"], {"a": choice("replace", "a", name="renamed")})
    assert [a.name for a in ready.candidate.agents] == ["renamed", "two"]


def client(kit):
    return TestClient(kit.create_app(), headers={"Authorization": "Bearer admin-test"})


def export(api, kit, selection):
    result = api.post(
        "/admin/config/export",
        json={
            "generation": kit.config.config_generation,
            "admin_key": "admin-test",
            "selection": selection,
        },
    )
    assert result.is_success, result.text
    return result.json()


def test_identical_package_reports_each_reuse_including_settings(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="admin-test")
    with client(kit) as api:
        api.portal.call(
            kit.apatch_config,
            {
                "agents": [agent("a", "support", description="private description")],
                "endpoints": [endpoint("service", "a")],
            },
        )
        body = {**export(api, kit, None), **edit(kit)}
        response = api.post("/admin/config/import/preview", json=body)
        assert response.is_success and "private description" not in response.text
        review = response.json()
        assert review["ready"] and not any(review["changes"].values())
        assert set(review["outcomes"]) == set(review["reused"]) == {"@workspace", "a", "service"}
        for key, row in review["outcomes"].items():
            assert row["action"] == "reuse" and row["target_id"] == key
        overwrite = api.post(
            "/admin/config/import/preview", json={**body, "strategy": "replace"}
        ).json()
        assert not any(overwrite["changes"].values()) and not overwrite["reused"]
        assert {row["action"] for row in overwrite["outcomes"].values()} == {"import"}


def test_selected_export_import_rebinds_default_and_skips_unselected_credentials(tmp_path):
    src = prepare_test_kit(
        state_dir=tmp_path / "source", admin_key="admin-test", agent_db="sqlite:///source.db"
    )
    with client(src) as api:
        for name in ["chosen", "excluded"]:
            assert api.post(
                "/admin/agents",
                json={
                    **edit(src),
                    "resource": {
                        "name": name,
                        "session_manager": {},
                        "memory_manager": {"database_url": f"sqlite:///{name}.db"},
                    },
                },
            ).is_success
        selected = src.config.agents[0]
        bundle = export(api, src, [selected.id])
        contents = read_package(bundle["package"], bundle["key"], "test")
        assert not contents.settings and len(contents.credentials) == 1
        assert "excluded" not in str(contents.credentials)
        assert "source.db" not in str(contents.credentials)
        assert len(contents.config.resources.databases) == 1
        full = export(api, src, None)
    dst = prepare_test_kit(
        state_dir=tmp_path / "target", admin_key="admin-test", agent_db="sqlite:///target.db"
    )
    with client(dst) as api:
        response = api.post(
            "/admin/config/import",
            json={
                **full,
                **edit(dst),
                "selection": [selected.id],
                "strategy": "replace",
                "apply": True,
            },
        )
        assert response.is_success and response.json()["applied"], response.text
        assert len(dst.config.agents) == len(dst.config.resources.databases) == 1
        assert (
            api.portal.call(dst.persistence.resolve, dst.config, "db_default") is dst.agent_database
        )
        assert (tmp_path / "target" / "target.db").exists()
        assert (tmp_path / "target" / "chosen.db").exists()
        assert not (tmp_path / "target" / "excluded.db").exists()


def test_merge_preserves_base_pins_and_blocks_unresolved_secrets(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="admin-test")
    with client(kit) as api:
        api.portal.call(
            kit.apatch_config,
            {
                "resources": {
                    "model_providers": [agent("provider", "team", base_url="https://test.invalid")]
                }
            },
        )
        path = "/admin/resources/model-providers/provider/secret"

        def set_key(value):
            result = api.put(path, json={**edit(kit), "value": value})
            assert result.is_success, result.text

        set_key("first-value")
        base = kit.config.config_generation
        set_key("second-value")
        api.portal.call(kit.apatch_config, {"agents": [agent("a", "test")]})
        latest = kit.config.config_generation
        payload = {
            **export(api, kit, ["provider", "a"]),
            **edit(kit),
            "base_generation": base,
            "strategy": "merge",
        }
        preview = api.post("/admin/config/import/preview", json=payload)
        assert preview.json()["conflicts"][0]["changes"] == ["credentials"]
        assert "first-value" not in preview.text and "second-value" not in preview.text
        assert api.post("/admin/config/import", json=payload).status_code == 409
        assert not kit.repository.list_snapshots()
        overwrite = api.post(
            "/admin/config/import/preview", json={**payload, "strategy": "replace"}
        ).json()
        assert not overwrite["changes"]["updated"]
        payload["resolutions"] = {"provider": choice("keep", "provider")}
        compared = api.post("/admin/config/import/preview", json=payload).json()
        assert compared["outcomes"]["provider"]["action"] == "keep"
        assert compared["outcomes"]["a"]["action"] == "add"
        assert [item["id"] for item in compared["changes"]["updated"]] == ["provider"]
        response = api.post("/admin/config/import", json=payload)
        assert response.json()["saved_generation"] == latest + 1
        assert len(kit.config.agents) == 1
        assert api.post("/admin/config/import", json=payload).status_code == 409
        for generation, expected in [
            (base, "first-value"),
            (latest, "second-value"),
            (latest + 1, "first-value"),
        ]:
            data = api.post(
                "/admin/config/export", json={"generation": generation, "admin_key": "admin-test"}
            ).json()
            assert list(
                read_package(data["package"], data["key"], "test").credentials.values()
            ) == [expected]


def test_cross_kind_collision_and_all_orchestration_references():
    source = workspace(
        agents=[agent("a", "A"), agent("b", "B")],
        orchestrations=[
            agent(
                "team",
                "team",
                kind="agent_as_tool",
                coordinator_ref="a",
                members=[{"agent_ref": "b"}],
            ),
            agent("group", "group", kind="swarm", agent_refs=["a", "b"], entry_agent_ref="a"),
            agent(
                "jobs",
                "jobs",
                kind="workflow",
                tasks=[
                    {"id": "a", "agent_ref": "a", "instruction": "do A"},
                    {"id": "b", "agent_ref": "b", "instruction": "do B", "dependency_refs": ["a"]},
                ],
            ),
        ],
    )
    base = workspace(resources={"mcp_servers": [agent("a", "docs", url="https://test.invalid")]})
    result = plan(source, base, ["team", "group", "jobs"])
    assert result.candidate
    copy_id = result.candidate.agents[0].id
    assert result.outcomes["a"]["action"] == "remap"
    assert result.outcomes["a"]["target_id"] == copy_id
    assert copy_id != "a"
    team, swarm, jobs = result.candidate.orchestrations
    assert team.coordinator_ref == swarm.agent_refs[0] == swarm.entry_agent_ref == copy_id
    assert jobs.tasks[0].agent_ref == copy_id
    assert jobs.tasks[1].dependency_refs == ["a"]
    assert result.candidate.resources.mcp_servers[0].id == "a"


def test_hidden_credential_change_is_visible_to_dependent_endpoint(tmp_path):
    kit = prepare_test_kit(state_dir=tmp_path, admin_key="admin-test")
    with client(kit) as api:
        api.portal.call(
            kit.apatch_config,
            {
                "resources": {
                    "model_providers": [agent("p", "team", base_url="https://test.invalid")],
                    "models": [{"id": "m", "provider_ref": "p", "model_name": "chat"}],
                },
                "agents": [agent("a", "demo", model_ref="m")],
                "endpoints": [endpoint("service", "a")],
            },
        )
        path = "/admin/resources/model-providers/p/secret"
        assert api.put(path, json={**edit(kit), "value": "first-value"}).is_success
        bundle = export(api, kit, ["p"])
        assert api.put(path, json={**edit(kit), "value": "second-value"}).is_success
        assert api.post("/admin/runtime/apply", json=edit(kit)).is_success
        body = {**bundle, **edit(kit), "resolutions": {"p": choice("replace", "p")}}
        preview = api.post("/admin/config/import/preview", json=body).json()
        assert preview["impact"]["indirect"] == ["service"]
        assert preview["conflicts"][0]["changes"] == ["credentials"]
        assert set(preview["conflicts"][0]["dependents"]) == {"team/chat", "demo", "service"}
        assert api.post("/admin/config/import", json=body).is_success
        transferred = export(api, kit, ["p"])
        assert list(
            read_package(transferred["package"], transferred["key"], "test").credentials.values()
        ) == ["first-value"]
