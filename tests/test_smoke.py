"""Smoke tests — verify imports and basic instantiation without network calls."""

import pytest


def test_config_loads():
    from dart.config import settings
    assert settings.kambi_offering == "unibet"
    assert "sqlite" in settings.database_url or "postgresql" in settings.database_url


def test_db_models_importable():
    from dart.db.models import (
        Base, Tournament, Player, Fixture, OddsSnapshot,
        MatchResult, MatchStats, PlayerRollingStats, H2HRecord,
        Prediction, ModelArtifact,
    )
    assert Tournament.__tablename__ == "tournaments"
    assert Player.__tablename__ == "players"


def test_engine_creates():
    from dart.db.engine import engine
    assert engine is not None


def test_tables_create(tmp_path):
    """Create all tables in a temporary in-memory DB."""
    from sqlalchemy import create_engine
    from dart.db.models import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    inspector = engine.dialect.get_table_names
    # If create_all runs without error, tables exist
    assert engine is not None


def test_kambi_parser():
    from dart.scrapers.odds.kambi_client import parse_kambi_event

    raw = {
        "id": 12345,
        "name": "van Gerwen vs Wright",
        "start": 1700000000000,
        "state": "UPCOMING",
        "participants": [
            {"name": "Michael van Gerwen"},
            {"name": "Peter Wright"},
        ],
        "path": [{"name": "PDC World Championship"}],
    }
    parsed = parse_kambi_event(raw)
    assert parsed["kambi_event_id"] == "12345"
    assert parsed["home_name"] == "Michael van Gerwen"
    assert parsed["away_name"] == "Peter Wright"
    assert parsed["tournament_name"] == "PDC World Championship"


def test_value_detector_ev():
    from dart.models.value_detector import _expected_value, _kelly_fraction

    ev = _expected_value(0.6, 2.0)
    assert abs(ev - 0.2) < 1e-9

    kelly = _kelly_fraction(0.6, 2.0)
    assert kelly is not None
    assert abs(kelly - 0.2) < 1e-9


def test_h2h_canonical_pair():
    from dart.features.h2h_features import _canonical_pair

    assert _canonical_pair(3, 1) == (1, 3)
    assert _canonical_pair(1, 3) == (1, 3)


def test_round_encoder():
    from dart.features.feature_store import _encode_round

    assert _encode_round("Final") == 10
    assert _encode_round("quarter-final") == 8
    assert _encode_round(None) == -1
    assert _encode_round("unknown stage") == -1
