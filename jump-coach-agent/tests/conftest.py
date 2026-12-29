import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests must never call a model API: any socket connection fails loudly."""

    def guard(*args, **kwargs):
        raise RuntimeError("Network access is disabled in tests")

    monkeypatch.setattr(socket.socket, "connect", guard)
    monkeypatch.setattr(socket, "create_connection", guard)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    """An empty data folder for every test: never the real athlete, library or traces."""
    from src.kb import evidence
    from src.planner import run
    monkeypatch.setenv("THP_DATA_DIR", str(tmp_path / "data"))
    for var in ("RETRIEVAL_METHOD", "RETRIEVAL_MODE", "RETRIEVAL_K"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(run, "_SAVER", None)
    evidence.chunks_by_id.cache_clear()
    evidence._by_video.cache_clear()
    return tmp_path / "data"
