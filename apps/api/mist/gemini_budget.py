"""Shared request reservations for the opt-in Gemini planner.

Every attempted call consumes its reservation even if the provider fails.
Store only timestamps and estimated input tokens, never request contents.
"""

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PATH = "/usage/budget.sqlite3"
_emergency_stop = None


def _stop_file(day):
    return Path(PATH).with_name(f"blocked-{day.isoformat()}")


def _now():
    return datetime.now(timezone.utc)


def _limit(name, default):
    value = int(os.environ.get("MIST_GEMINI_" + name, str(default)))
    if value < 0 or value > 2**63 - 1:
        raise ValueError("Invalid Gemini budget")
    return value


def _budget(action, cost=0):
    result = dict(used=0, limit=0, minute_used=0, minute_limit=0,
                  reset_at=None, reason="unavailable")
    try:
        if type(cost) is not int or cost < 0 or (action == "reserve" and cost == 0):
            return result
        daily = _limit("DAILY", 400)
        rpm = _limit("RPM", 12)
        tpm = _limit("TPM", 200_000)
        pacific = ZoneInfo("America/Los_Angeles")
        # Acquire the cross-process lock before reading the clock or counters.
        with closing(sqlite3.connect(PATH, timeout=3)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS calls (at REAL NOT NULL, tokens INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS provider_block (until REAL NOT NULL)")
            now = _now().astimezone(pacific)
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
            reset = midnight + timedelta(days=1)
            cutoff = now.timestamp() - 60
            # Keep the previous day's final minute across the Pacific reset.
            db.execute("DELETE FROM calls WHERE at < ? AND at <= ?", (midnight.timestamp(), cutoff))
            used = db.execute("SELECT count(*) FROM calls WHERE at >= ?", (midnight.timestamp(),)).fetchone()[0]
            recent, tokens = db.execute(
                "SELECT count(*), coalesce(sum(tokens), 0) FROM calls WHERE at > ?", (cutoff,)
            ).fetchone()
            if action == "block":
                db.execute("DELETE FROM provider_block")
                db.execute("INSERT INTO provider_block VALUES (?)", (reset.timestamp(),))
            blocked = db.execute("SELECT 1 FROM provider_block WHERE until > ?", (now.timestamp(),)).fetchone()
            reason = None
            if blocked or _emergency_stop == now.date() or _stop_file(now.date()).exists():
                reason = "provider"
            elif used >= daily:
                reason = "daily"
            elif recent >= rpm:
                reason = "minute"
            elif tokens + max(cost, 1) > tpm:
                reason = "input"
            elif action == "reserve":
                db.execute("INSERT INTO calls VALUES (?, ?)", (now.timestamp(), cost))
                used += 1
                recent += 1
            result.update(used=used, limit=daily, minute_used=recent, minute_limit=rpm,
                          reset_at=reset.isoformat(), reason=reason)
    except (sqlite3.Error, OSError, ValueError, OverflowError, KeyError):
        # Includes a failed commit, invalid configuration and missing time zone data.
        result["reason"] = "unavailable"
    return result


def reserve(cost: int):
    return _budget("reserve", cost)


def status(cost: int = 0):
    return _budget("status", cost)


def block():
    global _emergency_stop
    result = _budget("block")
    if result["reason"] == "unavailable":
        # SQLite may be locked even though the shared volume is writable.
        # Keep a process-local stop as well if the volume itself is offline.
        try:
            _emergency_stop = _now().astimezone(ZoneInfo("America/Los_Angeles")).date()
            _stop_file(_emergency_stop).touch()
        except (OSError, KeyError):
            pass
    return result
