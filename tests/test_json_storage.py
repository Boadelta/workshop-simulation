import json

from conftest import make_store
from workshop_sim import seed


def test_writes_are_atomic_and_leave_no_temp_files(tmp_path):
    store = make_store("json", tmp_path)
    store._write(store.data_dir / "jobs.json", [{"job_id": "A"}])
    store._write(store.data_dir / "jobs.json", [{"job_id": "B"}])
    assert store.get_jobs() == [{"job_id": "B"}]
    assert not list(store.data_dir.glob("*.tmp"))


def test_older_saved_config_gains_new_defaults(tmp_path):
    store = make_store("json", tmp_path)
    cfg = seed.default_config()
    del cfg["mandatory_activities"]
    del cfg["pressure_test_failure"]["replacement_uses_working_time"]
    (store.data_dir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    loaded = store.get_config()
    assert "pressure_test" in loaded["mandatory_activities"]
    assert loaded["pressure_test_failure"]["replacement_uses_working_time"] is False
