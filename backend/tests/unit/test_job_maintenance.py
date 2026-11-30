"""Job-table upkeep: stalled jobs are re-queued within the attempt limit, the AI queue never.

Also ties the typed AI request states to the database check that stores them.
"""

from __future__ import annotations

import asyncio
import re
import typing
from typing import Any

from procrastinate.jobs import Job, Status
from reconbench_app import job_maintenance
from reconbench_app.ai.ledger import RequestState
from reconbench_app.db.metadata import metadata
from reconbench_app.jobs import GENERAL_WORKER_QUEUES, MAX_INFRASTRUCTURE_ATTEMPTS


class _FakeJobManager:
    def __init__(self, stalled: dict[str, list[Job]]) -> None:
        self.stalled = stalled
        self.asked: list[tuple[str | None, float]] = []
        self.retried: list[int] = []
        self.finished: list[tuple[int, Status, bool]] = []

    async def get_stalled_jobs(
        self, *, queue: str | None = None, seconds_since_heartbeat: float = 30
    ) -> list[Job]:
        self.asked.append((queue, seconds_since_heartbeat))
        return self.stalled.get(queue or "", [])

    async def retry_job(self, job: Job) -> None:
        assert job.id is not None
        self.retried.append(job.id)

    async def finish_job(self, job: Job, status: Status, delete_job: bool) -> None:
        assert job.id is not None
        self.finished.append((job.id, status, delete_job))


def _job(job_id: int, queue: str, attempts: int) -> Job:
    return Job(
        id=job_id,
        queue=queue,
        lock=None,
        queueing_lock=None,
        task_name="reconbench.synthetic",
        task_kwargs={},
        attempts=attempts,
    )


def _run(manager: _FakeJobManager, queues: list[str]) -> job_maintenance.StalledJobOutcome:
    fake: Any = manager
    return asyncio.run(
        job_maintenance.retry_stalled_jobs(
            fake, queues=queues, max_attempts=MAX_INFRASTRUCTURE_ATTEMPTS
        )
    )


def test_a_stalled_job_is_requeued_while_it_has_attempts_left() -> None:
    manager = _FakeJobManager(
        {"mapping": [_job(1, "mapping", 0), _job(2, "mapping", MAX_INFRASTRUCTURE_ATTEMPTS - 2)]}
    )

    outcome = _run(manager, ["mapping"])

    assert outcome.retried == (1, 2)
    assert outcome.failed == ()
    assert manager.retried == [1, 2]
    assert manager.asked == [("mapping", job_maintenance.STALLED_WORKER_SECONDS)]


def test_a_stalled_job_out_of_attempts_is_marked_failed_not_requeued() -> None:
    manager = _FakeJobManager({"parse": [_job(3, "parse", MAX_INFRASTRUCTURE_ATTEMPTS - 1)]})

    outcome = _run(manager, ["parse"])

    assert outcome.retried == ()
    assert outcome.failed == (3,)
    assert manager.retried == []
    assert manager.finished == [(3, Status.FAILED, False)]


def test_only_the_queues_given_are_looked_at() -> None:
    manager = _FakeJobManager({"ai": [_job(4, "ai", 0)], "mapping": [_job(5, "mapping", 0)]})

    outcome = _run(manager, ["mapping"])

    assert outcome.retried == (5,)
    assert [queue for queue, _ in manager.asked] == ["mapping"]


def test_the_general_worker_runs_maintenance_and_never_the_ai_queue() -> None:
    assert job_maintenance.MAINTENANCE_QUEUE in GENERAL_WORKER_QUEUES
    assert "ai" not in GENERAL_WORKER_QUEUES


def test_the_stall_limit_is_longer_than_the_worker_heartbeat_timeout() -> None:
    # worker_main: heartbeat every 10 s, a worker counts as dead after 30 s.
    assert job_maintenance.STALLED_WORKER_SECONDS > 30


def test_request_state_type_lists_exactly_the_states_the_database_allows() -> None:
    check = next(
        str(constraint.sqltext)
        for constraint in metadata.tables["ai_request"].constraints
        if constraint.name == "ai_request_state_ck"
    )
    allowed = set(re.findall(r"'([a-z_]+)'::text", check))

    assert set(typing.get_args(RequestState)) == allowed
