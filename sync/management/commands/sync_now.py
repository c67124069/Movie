"""Run an immediate live sync against external movie APIs."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from sync.models import SyncJob
from sync.services import claim_next_job, enqueue_job, execute_job


class Command(BaseCommand):
    help = "Run a live sync now: fetch now_playing & upcoming from TMDB and enrich queued movies."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--max-enrich",
            type=int,
            default=5,
            help="Maximum number of newly queued enrich_movie jobs to execute immediately (default: 5).",
        )

    def handle(self, *args, **options) -> None:
        max_enrich: int = options["max_enrich"]

        self.stdout.write("Queueing now_playing and upcoming sync jobs...")
        enqueue_job(SyncJob.JobType.NOW_PLAYING)
        enqueue_job(SyncJob.JobType.UPCOMING)

        enriched = 0
        while True:
            job = claim_next_job()
            if job is None:
                break
            if job.job_type == SyncJob.JobType.ENRICH_MOVIE:
                if enriched >= max_enrich:
                    # Leave remaining enrich jobs queued for the background worker
                    job.status = SyncJob.Status.QUEUED
                    job.started_at = None
                    job.save(update_fields=["status", "started_at"])
                    break
                enriched += 1

            self.stdout.write(f"  Running job #{job.id}: {job.job_type} ({job.target_movie or 'global'})...")
            execute_job(job)
            self.stdout.write(
                f"    -> {job.status} (calls={job.provider_calls_made}"
                + (f", note={job.error}" if job.error else "")
                + ")"
            )

        self.stdout.write(self.style.SUCCESS("Live sync completed."))
