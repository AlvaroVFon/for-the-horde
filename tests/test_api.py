"""Tests del cliente de la API de hordeopen.com."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from for_the_horde.api import ApiError, Status, parse_status

FIXTURE = Path(__file__).parent / "fixtures" / "status_sample.json"


@pytest.fixture()
def payload() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_parses_all_rulesets(payload: dict) -> None:
    for ruleset in ("eu-pvp", "eu-rppvp", "us-pvp", "us-rppvp"):
        status = parse_status(payload, ruleset)
        assert isinstance(status, Status)
        assert status.ruleset == ruleset
        assert status.name
        assert status.state in {"open", "locked"}
        assert status.fetched_at.tzinfo is not None


def test_parses_fields(payload: dict) -> None:
    status = parse_status(payload, "eu-pvp")
    assert status.chance_score is None or 0 <= status.chance_score <= 100
    assert status.last_open is not None
    assert status.last_open.tzinfo is not None
    assert status.last_open_text().startswith(("hace", "sin", "0", "1", "2", "3"))
    assert status.label in {"ABIERTO", "CERRADO", "DESCONOCIDO"}


def test_missing_ruleset(payload: dict) -> None:
    with pytest.raises(ApiError):
        parse_status(payload, "kr-pvp")


def test_unknown_state_becomes_unknown(payload: dict) -> None:
    payload["rulesets"]["eu-pvp"]["state"] = "maintenance"
    assert parse_status(payload, "eu-pvp").state == "unknown"


def test_last_open_text_minutes() -> None:
    now = datetime.now(timezone.utc)
    status = Status(
        ruleset="eu-pvp",
        name="EU PvP",
        state="locked",
        at=now,
        last_open=now.replace(microsecond=0),
        last_lock=now,
        chance_score=40,
        chance_level="mid",
        openers=1,
        lockers=0,
        collected_at=now,
        fetched_at=now,
    )
    assert "s" in status.last_open_text()
    assert status.is_open is False
