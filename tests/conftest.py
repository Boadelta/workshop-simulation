import copy, sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workshop_sim import seed


@pytest.fixture
def scenario():
    def make(jobs):
        return {"config": seed.default_config(), "tools": seed.default_tools(),
                "assemblies": seed.default_assemblies(), "jobs": copy.deepcopy(jobs)}
    return make


def job(job_id, *lines, **kw):
    return {"job_id": job_id, "well_name": job_id, "assemblies": [
        {"template_id": t, "quantity": q} if isinstance(t, str) else t for t, q in lines], **kw}


def make_store(backend, tmp_path):
    """A fresh, empty storage backend. The SQL variant uses a temporary SQLite file, so no
    PostgreSQL is needed to run the tests (it is skipped when SQLAlchemy is not installed)."""
    if backend == "json":
        from json_storage import JsonStorage
        return JsonStorage(tmp_path / "data", tmp_path / "runs")
    pytest.importorskip("sqlalchemy")
    tmp_path.mkdir(parents=True, exist_ok=True)
    from sqlalchemy.orm import sessionmaker
    from database.connection import make_engine
    from database.models import Base
    from database.repositories import SqlStorage
    engine = make_engine(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)
    return SqlStorage(sessionmaker(bind=engine, expire_on_commit=False))


@pytest.fixture(params=["json", "sql"])
def backend_store(request, tmp_path):
    store = make_store(request.param, tmp_path)
    store.backend_name = request.param
    return store
