from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from meldfabric.config.models import SkillSource
from tests.support.workspace import prepare_test_kit
from tests.test_management_api import auth, catalog_digest, generation


def write_skill(root: Path, name: str, description: str) -> None:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n",
        encoding="utf-8",
    )


def test_directory_source_loads_only_bound_skills(tmp_path: Path) -> None:
    write_skill(tmp_path, "review", "Review workflow")
    write_skill(tmp_path, "duplicate", "Directory Skill")
    (tmp_path / "notes-workflow.md").write_text(
        "---\nname: notes\ndescription: Summarize notes\n---\nSummarize the decisions.",
        encoding="utf-8",
    )
    (tmp_path / "another-duplicate.md").write_text(
        "---\nname: duplicate\ndescription: Another Skill\n---\nInstructions",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("Ordinary documentation", encoding="utf-8")

    kit = prepare_test_kit(state_dir=tmp_path, admin_key="test-admin-key")
    source = SkillSource(id="skills_team", name="Team Skills", path=".")
    config = asyncio.run(
        kit.apatch_config(
            {
                "resources": {"skill_sources": [source.model_dump(mode="json")]},
                "agents": [
                    {
                        "id": f"agent_{name}",
                        "name": name,
                        "skill_source_refs": [{"skill_source_ref": source.id, "skill_name": name}],
                    }
                    for name in ("notes", "review")
                ],
            }
        )
    ).config
    scan = kit.skills.scan_source(config.resources.skill_sources[0])
    assert scan.status == "partial"
    assert {skill.name: skill.standalone for skill in scan.skills} == {
        "notes": True,
        "review": False,
    }
    assert scan.errors == ("Duplicate Skill name 'duplicate' in this source",)
    for agent in config.agents:
        [skill] = kit.skills.runtime_skills(config, agent.skill_source_refs)
        assert skill.name == agent.name


def test_imported_skill_package_is_immutable_and_survives_restore(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("MELDFABRIC_MASTER_KEY", "skill-package-test-master-key")
    system_db = f"sqlite:///{tmp_path / 'system.db'}"
    kit = prepare_test_kit(system_db, state_dir=tmp_path / "primary", admin_key="test-admin-key")
    manifest = b"---\nname: review\ndescription: Review the result\n---\n"
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("review/SKILL.md", manifest + b"Review instructions")
        archive.writestr("review/scripts/check.py", "print('Check the report')\n")
        archive.writestr("review/references/internal/checklist.md", "Run the checks")
        archive.writestr(
            "notes/SKILL.md", "---\nname: notes\ndescription: Summarize notes\n---\nTake notes."
        )
    invalid = BytesIO()
    with ZipFile(invalid, "w") as archive:
        archive.writestr("SKILL.md", manifest + b"invalid package")
        archive.writestr("../outside.md", "outside the package")

    def mutation(client):
        return {
            "expected_generation": generation(client),
            "expected_catalog_digest": catalog_digest(client),
        }

    def apply(client):
        response = client.post("/admin/runtime/apply", headers=auth(), json=mutation(client))
        assert response.is_success, response.text

    with TestClient(kit.create_app()) as client:
        base = "/admin/resources/skill-sources"
        files = [
            ("files", ("skills.zip", package.getvalue(), "application/zip")),
            ("files", ("invalid.zip", invalid.getvalue(), "application/zip")),
        ]
        preview = client.post(f"{base}/import-preview", headers=auth(), files=files)
        assert preview.is_success, preview.text
        assert "invalid file path" in preview.json()["errors"][0]
        uploaded = client.post(
            f"{base}/import",
            params=mutation(client),
            headers=auth(),
            files=files,
            data={"selected": [item["id"] for item in preview.json()["items"]]},
        )
        assert uploaded.is_success, uploaded.text
        skills = {item["name"]: item for item in uploaded.json()["items"]}
        skill, notes = skills["review"], skills["notes"]
        skill_id = skill["id"]
        client.portal.call(
            kit.apatch_config,
            {
                "agents": [
                    {
                        "id": "agent_review",
                        "name": "Reviewer",
                        "skill_source_refs": [
                            {"skill_source_ref": skill_id, "skill_name": "review"}
                        ],
                    }
                ]
            },
        )

        expected = mutation(client)
        updated = {**skill, "package_digest": notes["package_digest"]}
        resource_url = f"/admin/resources/skill_sources/{skill_id}"
        patched = client.patch(
            "/admin/config",
            headers=auth(),
            json={**expected, "patch": {"resources": {"skill_sources": [updated, notes]}}},
        )
        assert patched.status_code == 422, patched.text
        assert "Imported Skill packages are immutable" in patched.text
        assert generation(client) == expected["expected_generation"]
        edited = client.put(
            resource_url, headers=auth(), json={"resource": {**skill, "order": 1}, **expected}
        )
        assert edited.is_success, edited.text
        apply(client)

        exported = client.post(
            "/admin/config/export",
            headers=auth(),
            json={"generation": generation(client), "admin_key": "test-admin-key"},
        )
        assert exported.is_success, exported.text

    restored = prepare_test_kit(state_dir=tmp_path / "restored", admin_key="test-admin-key")
    with TestClient(restored.create_app()) as client:
        imported = client.post(
            "/admin/config/import",
            headers=auth(),
            json={**mutation(client), **exported.json(), "apply": True},
        )
        assert imported.is_success, imported.text
        snapshot = client.portal.call(restored.acreate_config_snapshot)
        deleted = client.delete(resource_url, params=mutation(client), headers=auth())
        assert deleted.is_success, deleted.text
        assert not restored.config.agents[0].skill_source_refs
        preview = client.get(f"/admin/config/snapshots/{snapshot.version}", headers=auth()).json()
        rollback = client.post(
            f"/admin/config/snapshots/{snapshot.version}/restore",
            headers=auth(),
            json={"confirm": True, "confirmation": preview["confirmation"], **mutation(client)},
        )
        assert rollback.is_success, rollback.text
        assert restored.runtime_config.config_generation == generation(client)
        [review] = restored.skills.runtime_skills(
            restored.runtime_config, restored.runtime_config.agents[0].skill_source_refs
        )
        assert review.instructions == "Review instructions"
        assert (review.path / "scripts/check.py").read_text() == "print('Check the report')\n"
        assert (review.path / "references/internal/checklist.md").read_text() == "Run the checks"
