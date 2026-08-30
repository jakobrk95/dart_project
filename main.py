"""CLI entry point for the dart betting analytics system.

Commands:
    scheduler       Start the APScheduler (blocking)
    scrape-odds     Manual one-shot odds scrape
    scrape-stats    Manual one-shot stats scrape for a fixture
    train           Train ML models (all or specific)
    backfill        Historical data backfill from Sportradar
    seed-players    Seed known PDC players into the DB
    init-db         Create / migrate database tables
"""

from __future__ import annotations

import argparse
import sys

import structlog


def _configure_logging(level: str = "INFO", json_logs: bool = False) -> None:
    import logging
    import structlog

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer() if not json_logs else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        logger_factory=structlog.PrintLoggerFactory(),
    )


def _init_db() -> None:
    """Run Alembic migrations to bring DB up to date."""
    from alembic.config import Config
    from alembic import command

    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    print("Database migrations applied.")


def _get_session():
    from dart.db.engine import SessionLocal
    return SessionLocal()


def cmd_scheduler(args) -> None:
    _init_db()
    from dart.scheduler.jobs import build_scheduler, _scheduler_instance
    import dart.scheduler.jobs as jobs_module

    scheduler = build_scheduler()
    jobs_module._scheduler_instance = scheduler

    log = structlog.get_logger()
    log.info("starting scheduler")

    # Run immediate discovery on startup
    from dart.scheduler.jobs import job_discover_fixtures
    job_discover_fixtures()

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("scheduler stopped")


def cmd_scrape_odds(args) -> None:
    _init_db()
    from dart.pipeline.odds_pipeline import OddsPipeline

    with _get_session() as session:
        pipeline = OddsPipeline(session)
        counts = pipeline.run()
    print(f"Scrape complete: {counts}")


def cmd_scrape_stats(args) -> None:
    _init_db()
    from dart.pipeline.stats_pipeline import StatsPipeline

    fixture_id = args.fixture_id
    if fixture_id is None:
        print("Error: --fixture-id is required for scrape-stats", file=sys.stderr)
        sys.exit(1)

    with _get_session() as session:
        pipeline = StatsPipeline(session)
        ok = pipeline.run_flashscore(fixture_id)
    print(f"Stats scrape {'succeeded' if ok else 'failed'} for fixture {fixture_id}")


def cmd_train(args) -> None:
    _init_db()
    model = args.model or "all"

    with _get_session() as session:
        if model in ("all", "winner"):
            from training.train_winner import run as train_winner
            train_winner(session)
        if model in ("all", "margin"):
            from training.train_margin import run as train_margin
            train_margin(session)
        if model in ("all", "player-stats"):
            from training.train_player_stats import run as train_player_stats
            train_player_stats(session)

    print("Training complete.")


def cmd_backfill(args) -> None:
    _init_db()
    from scripts.backfill_history import run as backfill

    with _get_session() as session:
        backfill(session, season_id=args.season_id)
    print("Backfill complete.")


def cmd_seed_players(args) -> None:
    _init_db()
    from scripts.seed_players import run as seed

    with _get_session() as session:
        seed(session)
    print("Players seeded.")


def cmd_init_db(args) -> None:
    _init_db()


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dart",
        description="Dart betting analytics system",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level",
    )
    parser.add_argument("--log-json", action="store_true", help="Emit JSON logs")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("scheduler", help="Start the APScheduler (blocking)")
    sub.add_parser("scrape-odds", help="One-shot odds scrape")

    stats_p = sub.add_parser("scrape-stats", help="Scrape stats for a fixture")
    stats_p.add_argument("--fixture-id", type=int, required=True, help="Fixture ID")

    train_p = sub.add_parser("train", help="Train ML models")
    train_p.add_argument(
        "--model",
        choices=["winner", "margin", "player-stats", "all"],
        default="all",
    )

    backfill_p = sub.add_parser("backfill", help="Sportradar historical backfill")
    backfill_p.add_argument("--season-id", type=str, default=None, help="Sportradar season ID")

    sub.add_parser("seed-players", help="Seed known PDC players")
    sub.add_parser("init-db", help="Run database migrations")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    _configure_logging(level=args.log_level, json_logs=args.log_json)

    dispatch = {
        "scheduler": cmd_scheduler,
        "scrape-odds": cmd_scrape_odds,
        "scrape-stats": cmd_scrape_stats,
        "train": cmd_train,
        "backfill": cmd_backfill,
        "seed-players": cmd_seed_players,
        "init-db": cmd_init_db,
    }

    handler = dispatch.get(args.command)
    if handler is None:
        parser.print_help()
        sys.exit(1)

    handler(args)


if __name__ == "__main__":
    main()
