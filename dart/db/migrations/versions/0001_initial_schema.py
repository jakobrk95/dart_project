"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-08-30

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tournaments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("organizer", sa.String(100), nullable=False),
        sa.Column("format", sa.String(50), nullable=True),
        sa.Column("legs_per_set", sa.Integer(), nullable=True),
        sa.Column("sets_to_win", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", "organizer", name="uq_tournament_name_org"),
    )
    op.create_table(
        "players",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("nationality", sa.String(100), nullable=True),
        sa.Column("pdc_ranking", sa.Integer(), nullable=True),
        sa.Column("flashscore_id", sa.String(100), nullable=True),
        sa.Column("sportradar_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("flashscore_id"),
        sa.UniqueConstraint("sportradar_id"),
    )
    op.create_table(
        "fixtures",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tournament_id", sa.Integer(), nullable=True),
        sa.Column("round", sa.String(100), nullable=True),
        sa.Column("player1_id", sa.Integer(), nullable=False),
        sa.Column("player2_id", sa.Integer(), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("kambi_event_id", sa.String(100), nullable=True),
        sa.Column("flashscore_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["tournament_id"], ["tournaments.id"]),
        sa.ForeignKeyConstraint(["player1_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["player2_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kambi_event_id"),
        sa.UniqueConstraint("flashscore_id"),
    )
    op.create_table(
        "odds_snapshots",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("fixture_id", sa.Integer(), nullable=False),
        sa.Column("scraped_at", sa.DateTime(), nullable=False),
        sa.Column("market_type", sa.String(100), nullable=False),
        sa.Column("selection", sa.String(200), nullable=False),
        sa.Column("decimal_odds", sa.Float(), nullable=False),
        sa.Column("implied_prob", sa.Float(), nullable=False),
        sa.Column("overround", sa.Float(), nullable=True),
        sa.Column("fair_prob", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["fixture_id"], ["fixtures.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "match_results",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("fixture_id", sa.Integer(), nullable=False),
        sa.Column("winner_id", sa.Integer(), nullable=True),
        sa.Column("player1_sets", sa.Integer(), nullable=True),
        sa.Column("player2_sets", sa.Integer(), nullable=True),
        sa.Column("player1_legs", sa.Integer(), nullable=True),
        sa.Column("player2_legs", sa.Integer(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["fixture_id"], ["fixtures.id"]),
        sa.ForeignKeyConstraint(["winner_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fixture_id"),
    )
    op.create_table(
        "match_stats",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("fixture_id", sa.Integer(), nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("three_dart_avg", sa.Float(), nullable=True),
        sa.Column("first_nine_avg", sa.Float(), nullable=True),
        sa.Column("checkout_pct", sa.Float(), nullable=True),
        sa.Column("max_180s", sa.Integer(), nullable=True),
        sa.Column("legs_won", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["fixture_id"], ["fixtures.id"]),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fixture_id", "player_id", name="uq_match_stats_fixture_player"),
    )
    op.create_table(
        "player_rolling_stats",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("player_id", sa.Integer(), nullable=False),
        sa.Column("as_of_date", sa.DateTime(), nullable=False),
        sa.Column("window_matches", sa.Integer(), nullable=False),
        sa.Column("avg_three_dart", sa.Float(), nullable=True),
        sa.Column("avg_first_nine", sa.Float(), nullable=True),
        sa.Column("avg_checkout_pct", sa.Float(), nullable=True),
        sa.Column("avg_180s", sa.Float(), nullable=True),
        sa.Column("elo_rating", sa.Float(), nullable=False),
        sa.Column("win_rate", sa.Float(), nullable=True),
        sa.Column("matches_played", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "player_id", "as_of_date", "window_matches",
            name="uq_rolling_stats_player_date_window",
        ),
    )
    op.create_table(
        "h2h_records",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("player1_id", sa.Integer(), nullable=False),
        sa.Column("player2_id", sa.Integer(), nullable=False),
        sa.Column("total_matches", sa.Integer(), nullable=False),
        sa.Column("player1_wins", sa.Integer(), nullable=False),
        sa.Column("avg_set_margin", sa.Float(), nullable=True),
        sa.Column("last_updated", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["player1_id"], ["players.id"]),
        sa.ForeignKeyConstraint(["player2_id"], ["players.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("player1_id", "player2_id", name="uq_h2h_players"),
    )
    op.create_table(
        "predictions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("fixture_id", sa.Integer(), nullable=False),
        sa.Column("model_version", sa.String(100), nullable=False),
        sa.Column("market_type", sa.String(100), nullable=False),
        sa.Column("selection", sa.String(200), nullable=False),
        sa.Column("model_prob", sa.Float(), nullable=False),
        sa.Column("fair_prob_market", sa.Float(), nullable=True),
        sa.Column("decimal_odds", sa.Float(), nullable=True),
        sa.Column("expected_value", sa.Float(), nullable=True),
        sa.Column("is_value_bet", sa.Boolean(), nullable=False),
        sa.Column("kelly_fraction", sa.Float(), nullable=True),
        sa.Column("outcome", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["fixture_id"], ["fixtures.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "model_artifacts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("trained_at", sa.DateTime(), nullable=False),
        sa.Column("val_brier_score", sa.Float(), nullable=True),
        sa.Column("val_log_loss", sa.Float(), nullable=True),
        sa.Column("val_accuracy", sa.Float(), nullable=True),
        sa.Column("artifact_path", sa.String(500), nullable=False),
        sa.Column("feature_names", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("model_name", "version", name="uq_model_name_version"),
    )


def downgrade() -> None:
    op.drop_table("model_artifacts")
    op.drop_table("predictions")
    op.drop_table("h2h_records")
    op.drop_table("player_rolling_stats")
    op.drop_table("match_stats")
    op.drop_table("match_results")
    op.drop_table("odds_snapshots")
    op.drop_table("fixtures")
    op.drop_table("players")
    op.drop_table("tournaments")
