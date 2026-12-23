from __future__ import annotations

import hashlib
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from meldfabric import AgentKit
from meldfabric.errors import ConfigurationError
from meldfabric.security import SecretCipher
from meldfabric.security.crypto import MasterKeyUnavailableError, SecretDecryptionError


def _worker_ciphertext(key_file: Path) -> bytes:
    cipher = SecretCipher.from_environment("TEST_DEFAULT_MASTER_KEY", default_path=key_file)
    return cipher.encrypt("worker-credential", associated_data="test")


def test_default_master_key_is_shared_by_concurrent_workers(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_DEFAULT_MASTER_KEY", raising=False)
    key_file = tmp_path / "keys" / "workspace.key"
    with ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        ciphertexts = list(pool.map(_worker_ciphertext, [key_file] * 8))
    cipher = SecretCipher.from_environment("TEST_DEFAULT_MASTER_KEY", default_path=key_file)
    assert all(
        cipher.decrypt(value, associated_data="test") == "worker-credential"
        for value in ciphertexts
    )
    if os.name == "posix":
        assert key_file.stat().st_mode & 0o777 == 0o600
    other = SecretCipher.from_environment(
        "TEST_DEFAULT_MASTER_KEY", default_path=tmp_path / "other-workspace.key"
    )
    assert other.key != cipher.key


def test_explicit_environment_overrides_default_without_overwriting_it(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_DEFAULT_MASTER_KEY", raising=False)
    key_file = tmp_path / "workspace.key"
    original = SecretCipher.from_environment("TEST_DEFAULT_MASTER_KEY", default_path=key_file)
    contents = key_file.read_bytes()
    monkeypatch.setenv("TEST_DEFAULT_MASTER_KEY", "explicit-test-master")
    override = SecretCipher.from_environment("TEST_DEFAULT_MASTER_KEY", default_path=key_file)
    assert override.key == hashlib.sha256(b"explicit-test-master").digest()
    assert override.key != original.key
    assert key_file.read_bytes() == contents


def test_invalid_default_key_is_not_silently_replaced(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_DEFAULT_MASTER_KEY", raising=False)
    key_file = tmp_path / "workspace.key"
    key_file.write_text("damaged")
    with pytest.raises(MasterKeyUnavailableError) as caught:
        SecretCipher.from_environment("TEST_DEFAULT_MASTER_KEY", default_path=key_file)
    assert caught.value.details["action"] == "restore_key_file_or_fix_permissions"
    assert key_file.read_text() == "damaged"


@pytest.mark.parametrize(
    "settings",
    [
        {"encryption_key": ""},
        {"encryption_key": "  "},
        {"encryption_key_env": ""},
        {"encryption_key_env": "NAME=VALUE"},
    ],
)
def test_invalid_encryption_options_fail_before_creating_workspace(tmp_path, settings):
    with pytest.raises(ConfigurationError, match="encryption_key"):
        AgentKit(state_dir=tmp_path, **settings)
    assert not list(tmp_path.iterdir())


def test_explicit_key_and_custom_environment_can_reopen_a_file_workspace(tmp_path, monkeypatch):
    monkeypatch.delenv("MELDFABRIC_MASTER_KEY", raising=False)
    kit = AgentKit(state_dir=tmp_path)
    app = kit.create_app(management_enabled=False)
    key_file = tmp_path / "keys" / f"{kit.runtime_config.workspace.id}.key"
    assert not key_file.exists()
    with TestClient(app) as client:
        key = key_file.read_text().strip()
        client.portal.call(
            lambda: kit.storage.secrets.put_secret("sample", kind="probe", value="original")
        )
    monkeypatch.setenv("MELDFABRIC_MASTER_KEY", "wrong-default")
    monkeypatch.setenv("CUSTOM_KEY", "wrong-custom")
    explicit = AgentKit(state_dir=tmp_path, encryption_key=key, encryption_key_env="CUSTOM_KEY")
    with TestClient(explicit.create_app(management_enabled=False)) as client:
        assert client.portal.call(explicit.storage.secrets.get_secret, "sample") == "original"
        assert key not in repr(explicit.repository.encryption)
    assert key_file.read_text().strip() == key
    key_file.unlink()
    custom = AgentKit(state_dir=tmp_path, encryption_key_env="CUSTOM_KEY")
    monkeypatch.setenv("CUSTOM_KEY", key)
    with TestClient(custom.create_app(management_enabled=False)) as client:
        assert client.portal.call(custom.storage.secrets.get_secret, "sample") == "original"
    assert not key_file.exists()


def test_different_keys_cannot_both_bind_the_same_new_workspace(tmp_path):
    system_db = f"sqlite:///{tmp_path / 'shared.db'}"
    barrier = Barrier(2)

    def bind(key):
        kit = AgentKit(system_db, state_dir=tmp_path / key, encryption_key=key)
        try:
            workspace = kit.repository.initialize().config.workspace.id
            barrier.wait(timeout=10)
            kit.repository.initialize_encryption(workspace)
            return True
        except SecretDecryptionError:
            return False
        finally:
            kit.repository.dispose()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(bind, ("first", "second"))) == [False, True]
