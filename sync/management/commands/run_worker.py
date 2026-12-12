"""Custom scheduler loop worker (no Celery needed — single SQLite & clean DB job locking)."""

from __future__ import annotations

import logging
import signal
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand

from sync.models import SyncJob
from sync.services import claim_next_job, enqueue_job, execute_job, recover_stale_jobs

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Run the Kino sync worker scheduler loop (daily 06:00 Asia/Tashkent, weekly refreshes, job queue)."

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._running = True

    def _handle_stop(self, signum, _frame) -> None:
        logger.info("Worker received signal %s; shutting down gracefully...", signum)
        self._running = False

    def handle(self, *args, **options) -> None:
        signal.signal(signal.SIGINT, self._handle_stop)
        signal.signal(signal.SIGTERM, self._handle_stop)

        tz = ZoneInfo(settings.TIME_ZONE)
        poll_seconds = settings.WORKER_POLL_SECONDS
        daily_hour = settings.DAILY_SYNC_HOUR
        last_daily_date = None
        last_weekly_iso = None

        recovered = recover_stale_jobs()
        if recovered:
            logger.warning("Recovered %d stale RUNNING SyncJobs after restart.", recovered)

        logger.info(
            "Kino Sync Worker started (poll=%ss, daily_hour=%02d:00 %s)",
            poll_seconds,
            daily_hour,
            settings.TIME_ZONE,
        )

        while self._running:
            now_local = datetime.now(tz)

            # Daily at 06:00 Asia/Tashkent: fetch now_playing, upcoming, popular
            if now_local.hour >= daily_hour and last_daily_date != now_local.date():
                enqueue_job(SyncJob.JobType.NOW_PLAYING)
                enqueue_job(SyncJob.JobType.UPCOMING)
                last_daily_date = now_local.date()
                logger.info("Enqueued daily shelves sync for %s", last_daily_date)

            # Weekly (Monday >= 07:00 Asia/Tashkent): refresh ratings & 4K discs
            iso_week = (now_local.isocalendar().year, now_local.isocalendar().week)
            if now_local.weekday() == 0 and now_local.hour >= 7 and last_weekly_iso != iso_week:
                enqueue_job(SyncJob.JobType.REFRESH_RATINGS)
                enqueue_job(SyncJob.JobType.REFRESH_DISCS)
                last_weekly_iso = iso_week
                logger.info("Enqueued weekly ratings & discs refresh for ISO week %s", iso_week)

            # Process queued jobs sequentially with atomic DB locking
            processed_any = False
            while self._running:
                job = claim_next_job()
                if job is None:
                    break
                processed_any = True
                logger.info("Executing SyncJob #%s (%s)...", job.id, job.job_type)
                execute_job(job)
                logger.info(
                    "Finished SyncJob #%s -> %s (%d calls)",
                    job.id,
                    job.status,
                    job.provider_calls_made,
                )

            if not processed_any and self._running:
                recover_stale_jobs()
                time.sleep(poll_seconds)

        logger.info("Kino Sync Worker stopped cleanly.")
