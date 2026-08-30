"""SQLAlchemy ORM models — single source of truth for the schema."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# tournaments
# ---------------------------------------------------------------------------
class Tournament(Base):
    __tablename__ = "tournaments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    organizer: Mapped[str] = mapped_column(String(100), nullable=False, default="PDC")
    format: Mapped[str] = mapped_column(String(50), nullable=True)  # e.g. "sets" or "legs"
    legs_per_set: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sets_to_win: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    fixtures: Mapped[list[Fixture]] = relationship("Fixture", back_populates="tournament")

    __table_args__ = (UniqueConstraint("name", "organizer", name="uq_tournament_name_org"),)


# ---------------------------------------------------------------------------
# players
# ---------------------------------------------------------------------------
class Player(Base):
    __tablename__ = "players"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    nationality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pdc_ranking: Mapped[int | None] = mapped_column(Integer, nullable=True)
    flashscore_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    sportradar_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
class Fixture(Base):
    __tablename__ = "fixtures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tournament_id: Mapped[int | None] = mapped_column(ForeignKey("tournaments.id"), nullable=True)
    round: Mapped[str | None] = mapped_column(String(100), nullable=True)
    player1_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    player2_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="UPCOMING")
    kambi_event_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    flashscore_id: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    tournament: Mapped[Tournament | None] = relationship("Tournament", back_populates="fixtures")
    player1: Mapped[Player] = relationship("Player", foreign_keys=[player1_id])
    player2: Mapped[Player] = relationship("Player", foreign_keys=[player2_id])
    odds_snapshots: Mapped[list[OddsSnapshot]] = relationship(
        "OddsSnapshot", back_populates="fixture"
    )
    result: Mapped[MatchResult | None] = relationship("MatchResult", back_populates="fixture")
    stats: Mapped[list[MatchStats]] = relationship("MatchStats", back_populates="fixture")
    predictions: Mapped[list[Prediction]] = relationship("Prediction", back_populates="fixture")


# ---------------------------------------------------------------------------
# odds_snapshots
# ---------------------------------------------------------------------------
class OddsSnapshot(Base):
    __tablename__ = "odds_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=func.now())
    market_type: Mapped[str] = mapped_column(String(100), nullable=False)  # e.g. "MATCH_WINNER"
    selection: Mapped[str] = mapped_column(String(200), nullable=False)  # player name / outcome
    decimal_odds: Mapped[float] = mapped_column(Float, nullable=False)
    implied_prob: Mapped[float] = mapped_column(Float, nullable=False)
    overround: Mapped[float | None] = mapped_column(Float, nullable=True)
    fair_prob: Mapped[float | None] = mapped_column(Float, nullable=True)

    fixture: Mapped[Fixture] = relationship("Fixture", back_populates="odds_snapshots")


# ---------------------------------------------------------------------------
# match_results
# ---------------------------------------------------------------------------
class MatchResult(Base):
    __tablename__ = "match_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False, unique=True)
    winner_id: Mapped[int | None] = mapped_column(ForeignKey("players.id"), nullable=True)
    player1_sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    player2_sets: Mapped[int | None] = mapped_column(Integer, nullable=True)
    player1_legs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    player2_legs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    fixture: Mapped[Fixture] = relationship("Fixture", back_populates="result")
    winner: Mapped[Player | None] = relationship("Player", foreign_keys=[winner_id])


# ---------------------------------------------------------------------------
# match_stats
# ---------------------------------------------------------------------------
class MatchStats(Base):
    __tablename__ = "match_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    three_dart_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    first_nine_avg: Mapped[float | None] = mapped_column(Float, nullable=True)
    checkout_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_180s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    legs_won: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    fixture: Mapped[Fixture] = relationship("Fixture", back_populates="stats")
    player: Mapped[Player] = relationship("Player")

    __table_args__ = (
        UniqueConstraint("fixture_id", "player_id", name="uq_match_stats_fixture_player"),
    )


# ---------------------------------------------------------------------------
# player_rolling_stats
# ---------------------------------------------------------------------------
class PlayerRollingStats(Base):
    __tablename__ = "player_rolling_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    as_of_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    window_matches: Mapped[int] = mapped_column(Integer, nullable=False)  # 5, 10, or 20
    avg_three_dart: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_first_nine: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_checkout_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_180s: Mapped[float | None] = mapped_column(Float, nullable=True)
    elo_rating: Mapped[float] = mapped_column(Float, nullable=False, default=1500.0)
    win_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    matches_played: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    player: Mapped[Player] = relationship("Player")

    __table_args__ = (
        UniqueConstraint(
            "player_id", "as_of_date", "window_matches",
            name="uq_rolling_stats_player_date_window",
        ),
    )


# ---------------------------------------------------------------------------
# h2h_records
# ---------------------------------------------------------------------------
class H2HRecord(Base):
    __tablename__ = "h2h_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player1_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    player2_id: Mapped[int] = mapped_column(ForeignKey("players.id"), nullable=False)
    total_matches: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    player1_wins: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_set_margin: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_updated: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    player1: Mapped[Player] = relationship("Player", foreign_keys=[player1_id])
    player2: Mapped[Player] = relationship("Player", foreign_keys=[player2_id])

    __table_args__ = (
        UniqueConstraint("player1_id", "player2_id", name="uq_h2h_players"),
    )


# ---------------------------------------------------------------------------
# predictions
# ---------------------------------------------------------------------------
class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_id: Mapped[int] = mapped_column(ForeignKey("fixtures.id"), nullable=False)
    model_version: Mapped[str] = mapped_column(String(100), nullable=False)
    market_type: Mapped[str] = mapped_column(String(100), nullable=False)
    selection: Mapped[str] = mapped_column(String(200), nullable=False)
    model_prob: Mapped[float] = mapped_column(Float, nullable=False)
    fair_prob_market: Mapped[float | None] = mapped_column(Float, nullable=True)
    decimal_odds: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_value_bet: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    kelly_fraction: Mapped[float | None] = mapped_column(Float, nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(50), nullable=True)  # WIN/LOSS/VOID/NULL
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    fixture: Mapped[Fixture] = relationship("Fixture", back_populates="predictions")


# ---------------------------------------------------------------------------
# model_artifacts
# ---------------------------------------------------------------------------
class ModelArtifact(Base):
    __tablename__ = "model_artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    trained_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=func.now())
    val_brier_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    val_log_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    val_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    artifact_path: Mapped[str] = mapped_column(String(500), nullable=False)
    feature_names: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (UniqueConstraint("model_name", "version", name="uq_model_name_version"),)
