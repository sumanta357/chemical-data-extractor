import pytest


@pytest.fixture(autouse=True)
def isolated_jobs(monkeypatch):
    # Stubbed background runners leave queued jobs. Never share that queue across tests.
    import app
    monkeypatch.setattr(app, "searches", {})
