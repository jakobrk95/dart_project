"""APScheduler job definitions.

Job schedule:
  - 08:00 UTC daily  → discover fixtures in next N days, schedule per-fixture jobs
  - T-24h, T-6h, T-1h → odds snapshot jobs (T-1h also generates predictions)
  - Live window       → poll Kambi every 5 min until FINISHED
  - T+15 post-finish  → scrape Flashscore, recalculate features, update outcomes
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import structlog
from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from dart.config import settings
from dart.db.engine import SessionLocal
from dart.db.models import Fixture

log = structlog.get_logger()

_POLL_INTERVAL_SECONDS = 300  # 5 minutes
_POST_FINISH_DELAY_MINUTES = 15


def build_scheduler(database_url: str | None = None) -> BlockingScheduler:
    db_url = database_url or settings.database_url
    jobstores = {"default": SQLAlchemyJobStore(url=db_url)}
    executors = {"default": ThreadPoolExecutor(max_workers=4)}
    job_defaults = {"coalesce": True, "max_instances": 1, "misfire_grace_time": 3600}

    scheduler = BlockingScheduler(
        jobstores=jobstores,
        executors=executors,
        job_defaults=job_defaults,
        timezone=settings.scheduler_timezone,
    )

    # Daily discovery at 08:00 UTC
    scheduler.add_job(
        job_discover_fixtures,
        CronTrigger(hour=8, minute=0, timezone="UTC"),
        id="daily_discovery",
        replace_existing=True,
    )

    return scheduler


# ---------------------------------------------------------------------------
# Job: discover fixtures
# ---------------------------------------------------------------------------

def job_discover_fixtures() -> None:
    """Discover upcoming dart fixtures and schedule per-fixture jobs."""
    log.info("job_discover_fixtures: starting")
    from dart.pipeline.odds_pipeline import OddsPipeline

    with SessionLocal() as session:
        pipeline = OddsPipeline(session)
        counts = pipeline.run()

    log.info("job_discover_fixtures: odds fetched", **counts)

    # Schedule per-fixture snapshot jobs
    _schedule_fixture_jobs()


def _schedule_fixture_jobs() -> None:
    """For each upcoming fixture, schedule T-24h, T-6h, T-1h jobs."""
    from dart.scheduler.jobs import _get_scheduler_instance  # lazy to avoid circular

    scheduler = _get_scheduler_instance()
    now = datetime.now(tz=timezone.utc)
    cutoff = now + timedelta(days=settings.discovery_days_ahead)

    with SessionLocal() as session:
        fixtures = (
            session.query(Fixture)
            .filter(
                Fixture.status == "UPCOMING",
                Fixture.scheduled_at.isnot(None),
                Fixture.scheduled_at <= cutoff,
                Fixture.scheduled_at >= now,
            )
            .all()
        )
        fixture_data = [(f.id, f.scheduled_at) for f in fixtures]

    for fixture_id, scheduled_at in fixture_data:
        _ensure_fixture_jobs(scheduler, fixture_id, scheduled_at)


_scheduler_instance: BlockingScheduler | None = None


def _get_scheduler_instance() -> BlockingScheduler:
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = build_scheduler()
    return _scheduler_instance


def _ensure_fixture_jobs(scheduler, fixture_id: int, scheduled_at: datetime) -> None:
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)

    offsets = [
        ("t_minus_24h", timedelta(hours=-24)),
        ("t_minus_6h", timedelta(hours=-6)),
        ("t_minus_1h", timedelta(hours=-1)),
    ]

    for suffix, delta in offsets:
        run_time = scheduled_at + delta
        job_id = f"odds_snapshot_{fixture_id}_{suffix}"
        if run_time > datetime.now(tz=timezone.utc):
            try:
                scheduler.add_job(
                    job_odds_snapshot,
                    DateTrigger(run_date=run_time),
                    id=job_id,
                    args=[fixture_id, suffix == "t_minus_1h"],  # last one → predict
                    replace_existing=True,
                )
                log.debug("scheduled", job_id=job_id, run_at=run_time.isoformat())
            except Exception as exc:
                log.warning("could not schedule job", job_id=job_id, error=str(exc))

    # Schedule live poll start at match time
    poll_job_id = f"live_poll_{fixture_id}"
    try:
        scheduler.add_job(
            job_start_live_poll,
            DateTrigger(run_date=scheduled_at),
            id=poll_job_id,
            args=[fixture_id],
            replace_existing=True,
        )
    except Exception as exc:
        log.warning("could not schedule live poll", fixture_id=fixture_id, error=str(exc))


# ---------------------------------------------------------------------------
# Job: odds snapshot
# ---------------------------------------------------------------------------

def job_odds_snapshot(fixture_id: int, generate_predictions: bool = False) -> None:
    """Take an odds snapshot for a fixture. Optionally generate predictions."""
    log.info("job_odds_snapshot", fixture_id=fixture_id, predict=generate_predictions)
    from dart.pipeline.odds_pipeline import OddsPipeline

    with SessionLocal() as session:
        fixture = session.get(Fixture, fixture_id)
        if fixture is None or fixture.status not in ("UPCOMING", "STARTED"):
            return

        # Re-scrape just this fixture's odds via the full pipeline
        # (the pipeline will update odds for all fixtures — acceptable overhead)
        pipeline = OddsPipeline(session)
        pipeline.run()

    if generate_predictions:
        job_generate_predictions(fixture_id)


# ---------------------------------------------------------------------------
# Job: generate predictions
# ---------------------------------------------------------------------------

def job_generate_predictions(fixture_id: int) -> None:
    """Build features and run ML models for a fixture."""
    log.info("job_generate_predictions", fixture_id=fixture_id)
    try:
        from dart.features.feature_store import FeatureStore
        from dart.models.match_winner import MatchWinnerModel
        from dart.models.value_detector import ValueDetector

        with SessionLocal() as session:
            store = FeatureStore(session)
            features = store.build_fixture_features(fixture_id)
            if features is None:
                log.warning("no features for fixture", fixture_id=fixture_id)
                return

            model = MatchWinnerModel.load_active(session)
            if model is None:
                log.warning("no active match winner model")
                return

            prob_p1 = model.predict_proba_single(features)
            detector = ValueDetector(session)
            detector.evaluate_and_save(fixture_id, prob_p1, model.version)
    except Exception as exc:
        log.error("prediction job failed", fixture_id=fixture_id, error=str(exc))


# ---------------------------------------------------------------------------
# Job: live polling
# ---------------------------------------------------------------------------

def job_start_live_poll(fixture_id: int) -> None:
    """Begin polling Kambi for fixture status every 5 min."""
    log.info("job_start_live_poll", fixture_id=fixture_id)
    from dart.scrapers.odds.kambi_client import KambiClient

    client = KambiClient()
    max_polls = 60  # 5 hours max
    polls = 0

    while polls < max_polls:
        with SessionLocal() as session:
            fixture = session.get(Fixture, fixture_id)
            if fixture is None:
                return

            kambi_id = fixture.kambi_event_id
            if not kambi_id:
                return

            status = client.get_event_status(kambi_id)
            log.debug("poll", fixture_id=fixture_id, status=status)

            if status in ("FINISHED", "RESULTED"):
                fixture.status = "FINISHED"
                session.commit()
                break

            if status in ("CANCELLED", "ABANDONED"):
                fixture.status = status
                session.commit()
                return

        polls += 1
        time.sleep(_POLL_INTERVAL_SECONDS)

    # Schedule post-match scrape
    job_post_match(fixture_id)


def job_post_match(fixture_id: int) -> None:
    """Wait 15 min after match ends, then scrape stats and update predictions."""
    log.info("job_post_match: waiting", fixture_id=fixture_id, delay_min=_POST_FINISH_DELAY_MINUTES)
    time.sleep(_POST_FINISH_DELAY_MINUTES * 60)

    log.info("job_post_match: scraping stats", fixture_id=fixture_id)
    from dart.pipeline.stats_pipeline import StatsPipeline
    from dart.features.player_features import recalculate_rolling_stats
    from dart.features.h2h_features import update_h2h

    with SessionLocal() as session:
        pipeline = StatsPipeline(session)
        success = pipeline.run_flashscore(fixture_id)
        if success:
            fixture = session.get(Fixture, fixture_id)
            if fixture:
                recalculate_rolling_stats(session, fixture.player1_id)
                recalculate_rolling_stats(session, fixture.player2_id)
                update_h2h(session, fixture.player1_id, fixture.player2_id)
                _update_prediction_outcome(session, fixture_id)
            session.commit()


def _update_prediction_outcome(session, fixture_id: int) -> None:
    """Mark prediction outcomes WIN/LOSS based on match result."""
    from dart.db.models import MatchResult, Prediction

    result = session.query(MatchResult).filter_by(fixture_id=fixture_id).first()
    if not result or not result.winner_id:
        return

    preds = session.query(Prediction).filter_by(fixture_id=fixture_id).all()
    fixture = session.get(Fixture, fixture_id)
    if not fixture:
        return

    for pred in preds:
        if pred.market_type == "MATCH_WINNER":
            # selection is player name — match to winner
            winner_player = session.get(
                __import__("dart.db.models", fromlist=["Player"]).Player, result.winner_id
            )
            if winner_player and pred.selection == winner_player.name:
                pred.outcome = "WIN"
            else:
                pred.outcome = "LOSS"
