import pytest
from celery.beat import PersistentScheduler
from celery.signals import heartbeat_sent

from config.liveness import LiveScheduler


@pytest.fixture
def alive(tmp_path, monkeypatch):
    path = tmp_path / "alive"
    monkeypatch.setenv("LIVENESS_FILE", str(path))
    return path


def test_a_worker_heartbeat_touches_the_file(alive):
    heartbeat_sent.send(sender=None)
    assert alive.exists()


def test_every_pass_of_beat_touches_the_file(alive, monkeypatch):
    monkeypatch.setattr(PersistentScheduler, "tick", lambda self: 7)
    assert LiveScheduler.tick(LiveScheduler.__new__(LiveScheduler)) == 7
    assert alive.exists()


def test_nothing_is_written_without_the_setting(alive, monkeypatch):
    monkeypatch.delenv("LIVENESS_FILE")
    heartbeat_sent.send(sender=None)
    assert not alive.exists()
