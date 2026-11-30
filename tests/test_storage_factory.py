import pytest
import storage
import json_storage
from storage import StorageError, get_storage


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "_instance", None)
    monkeypatch.setattr(json_storage, "ROOT", tmp_path)
    return monkeypatch


def test_json_is_used_when_requested(fresh):
    fresh.setenv("STORAGE_BACKEND", "json")
    assert get_storage().backend == "json"


def test_unknown_backend_is_an_error(fresh):
    fresh.setenv("STORAGE_BACKEND", "mongodb")
    with pytest.raises(StorageError):
        get_storage()


def test_instance_is_cached(fresh):
    fresh.setenv("STORAGE_BACKEND", "json")
    assert get_storage() is get_storage()
