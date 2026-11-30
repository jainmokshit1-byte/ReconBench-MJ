"""Upkeep of the Procrastinate job table, run as periodic tasks on the general worker.

Two gaps left jobs in the table for good:

* Finished jobs were never removed, so every failure stayed counted (the Health page stayed
  degraded weeks after the cause was fixed). ``remove_old_jobs`` deletes jobs that reached a
  final state more than ``JOB_RETENTION_HOURS`` ago.
* Procrastinate removes a worker that stopped sending heartbeats but never re-queues the job
  it was running, so that job stays ``doing`` forever. ``retry_stalled_jobs`` re-queues it,
  within the same attempt limit as an infrastructure retry; past that limit the job is marked
  failed so it shows up instead of hanging.

Only the general worker's queues are touched. Jobs on the AI queue are never re-queued here:
a re-run could call a provider again, and the AI worker has its own lease sweeps.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import structlog
from procrastinate.jobs import Status
from procrastinate.manager import JobManager

logger = structlog.get_logger(__name__)

MAINTENANCE_QUEUE = "maintenance"
JOB_RETENTION_HOURS = 7 * 24
# A worker sends a heartbeat every 10 s and is treated as dead after 30 s
# (worker_main); a job counts as stalled only once its worker has been silent for longer.
STALLED_WORKER_SECONDS = 60
JOB_CLEANUP_CRON = "17 3 * * *"
STALLED_JOB_CRON = "*/5 * * * *"


@dataclass(frozen=True)
class StalledJobOutcome:
    retried: tuple[int, ...]
    failed: tuple[int, ...]


async def remove_old_jobs(job_manager: JobManager) -> None:
    """Delete jobs that ended (succeeded, failed, cancelled, aborted) before the retention."""

    await job_manager.delete_old_jobs(
        nb_hours=JOB_RETENTION_HOURS,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )
    logger.info("procrastinate_old_jobs_removed", retention_hours=JOB_RETENTION_HOURS)


async def retry_stalled_jobs(
    job_manager: JobManager, *, queues: Iterable[str], max_attempts: int
) -> StalledJobOutcome:
    """Re-queue ``doing`` jobs whose worker is gone; fail those out of attempts."""

    retried: list[int] = []
    failed: list[int] = []
    for queue in queues:
        stalled = await job_manager.get_stalled_jobs(
            queue=queue, seconds_since_heartbeat=STALLED_WORKER_SECONDS
        )
        for job in stalled:
            assert job.id is not None
            # retry_job adds one attempt, as an infrastructure retry does.
            if job.attempts + 1 < max_attempts:
                await job_manager.retry_job(job)
                retried.append(job.id)
                outcome = "retried"
            else:
                await job_manager.finish_job(job, status=Status.FAILED, delete_job=False)
                failed.append(job.id)
                outcome = "failed"
            logger.warning(
                "procrastinate_stalled_job",
                job_id=job.id,
                task_name=job.task_name,
                queue=queue,
                attempts=job.attempts,
                outcome=outcome,
            )
    return StalledJobOutcome(retried=tuple(retried), failed=tuple(failed))


__all__ = [
    "JOB_CLEANUP_CRON",
    "JOB_RETENTION_HOURS",
    "MAINTENANCE_QUEUE",
    "STALLED_JOB_CRON",
    "STALLED_WORKER_SECONDS",
    "StalledJobOutcome",
    "remove_old_jobs",
    "retry_stalled_jobs",
]
