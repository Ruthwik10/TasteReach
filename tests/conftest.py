import shutil

import pytest

import config
from agents import llm
from data.generate_data import write_databases


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory):
    """Fresh databases in a temp folder, so tests never touch the demo data."""
    folder = tmp_path_factory.mktemp("data")
    write_databases(folder / "poc.db", folder / "truth.db")
    return folder


@pytest.fixture(scope="session")
def poc_db(data_dir):
    return data_dir / "poc.db"


@pytest.fixture
def app_db(data_dir, tmp_path, monkeypatch):
    """A private copy of the databases that the app code uses during one test."""
    for name in ("poc.db", "truth.db"):
        shutil.copy(data_dir / name, tmp_path / name)
    monkeypatch.setattr(config, "POC_DB", tmp_path / "poc.db")
    monkeypatch.setattr(config, "TRUTH_DB", tmp_path / "truth.db")
    return tmp_path / "poc.db"


@pytest.fixture(autouse=True)
def fresh_rate_limiter():
    """Fake LLM calls must not use up the real requests-per-minute allowance."""
    llm._calls.clear()
