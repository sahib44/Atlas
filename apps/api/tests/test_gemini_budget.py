from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from datetime import datetime, timedelta, timezone

import pytest

from mist import gemini_budget as budget


@pytest.fixture
def clock(tmp_path, monkeypatch):
    for key in ("DAILY", "RPM", "TPM"):
        monkeypatch.delenv("MIST_GEMINI_" + key, raising=False)
    monkeypatch.setattr(budget, "_emergency_stop", None)
    monkeypatch.setattr(budget, "PATH", str(tmp_path / "budget.sqlite3"))
    current = [datetime(2027, 3, 14, 7, 59, 45, tzinfo=timezone.utc)]
    monkeypatch.setattr(budget, "_now", lambda: current[0])

    def advance(seconds):
        current[0] += timedelta(seconds=seconds)

    return advance


def test_pacific_midnight_and_rolling_minute_are_independent(clock, monkeypatch):
    monkeypatch.setenv("MIST_GEMINI_DAILY", "1")
    monkeypatch.setenv("MIST_GEMINI_RPM", "1")
    assert budget.reserve(10) == {
        "used": 1, "limit": 1, "minute_used": 1, "minute_limit": 1,
        "reset_at": "2027-03-14T00:00:00-08:00", "reason": None,
    }
    assert budget.reserve(10)["reason"] == "daily"
    clock(15)
    assert budget.status()["reset_at"] == "2027-03-15T00:00:00-07:00"
    assert budget.status()["used"] == 0
    clock(44.999)
    assert budget.reserve(10)["reason"] == "minute"
    clock(0.001)
    assert budget.reserve(10)["reason"] is None


def test_provider_block_persists_until_pacific_midnight(clock):
    budget.reserve(100)
    assert budget.block()["reason"] == "provider"
    clock(14)
    assert budget.status()["reason"] == budget.reserve(1)["reason"] == "provider"
    assert budget.status()["used"] == 1
    clock(1)
    assert budget.reserve(1)["reason"] is None


def test_token_budget_counts_only_successful_reservations(clock, monkeypatch):
    assert budget.status()["limit"] == 400
    assert budget.status()["minute_limit"] == 12
    assert budget.reserve(200_001)["reason"] == "input"
    monkeypatch.setenv("MIST_GEMINI_TPM", "20")
    assert budget.reserve(15)["reason"] is None
    assert budget.status(6)["reason"] == "input"
    assert budget.reserve(6)["reason"] == "input"
    assert budget.reserve(5)["reason"] is None
    assert budget.status()["reason"] == "input"
    assert budget.status()["used"] == 2
    clock(60)
    assert budget.reserve(20)["reason"] is None


def _reserve_in_process(path, instant):
    budget.PATH = path
    budget._now = lambda: instant
    return budget.reserve(50)["reason"]


def test_independent_processes_contend_for_last_request(clock, monkeypatch):
    monkeypatch.setenv("MIST_GEMINI_DAILY", "2")
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        futures = [pool.submit(_reserve_in_process, budget.PATH, budget._now()) for _ in range(8)]
        results = [future.result(timeout=15) for future in futures]
    assert results.count(None) == 2
    assert results.count("daily") == 6
    assert budget.status()["used"] == 2


def test_unusable_budget_fails_closed(clock, monkeypatch, tmp_path):
    for value in (0, -1, None, 1.5, True):
        assert budget.reserve(value)["reason"] == "unavailable"
    monkeypatch.setenv("MIST_GEMINI_RPM", "invalid")
    assert budget.reserve(1)["reason"] == "unavailable"
    monkeypatch.delenv("MIST_GEMINI_RPM")
    monkeypatch.setattr(budget, "PATH", str(tmp_path))
    assert budget.status()["reason"] == budget.reserve(10)["reason"] == budget.block()["reason"] == "unavailable"


def test_provider_stop_survives_failed_database_write(clock, monkeypatch):
    def locked(*args, **kwargs):
        raise budget.sqlite3.OperationalError("locked")

    with monkeypatch.context() as transient:
        transient.setattr(budget.sqlite3, "connect", locked)
        assert budget.block()["reason"] == "unavailable"
    budget._emergency_stop = None  # simulate a fresh process
    assert budget.reserve(1)["reason"] == "provider"
    clock(15)
    assert budget.reserve(1)["reason"] is None
