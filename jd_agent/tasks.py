"""Runs long work in the background, with progress and cancel."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .models import Problem, Task, now
from .store import Store

log = logging.getLogger(__name__)


class Progress:
    """Passed to long functions. Call it as progress("Writing questions", done, total)."""

    def __init__(self, report: Callable[[str, int, int], None] | None = None) -> None:
        self._report = report

    def __call__(self, message: str, done: int = 0, total: int = 0) -> None:
        if self._report:
            self._report(message, done, total)


class Tasks:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._running: dict[tuple[str, str], tuple[Task, asyncio.Task]] = {}

    def start(self, job_id: str, kind: str, work: Callable[[Progress], Awaitable[str | None]]) -> Task:
        """`work` saves its own result, as its last step. A result is therefore complete or not there at all.
        It can return a message for the user."""
        key = (job_id, kind)
        if key in self._running:
            raise Problem("This is already running.")
        task = Task(job_id=job_id, kind=kind, message="Starting")
        self.store.save_task(task)
        self._running[key] = (task, asyncio.create_task(self._run(key, task, work)))
        return task

    def running(self, job_id: str) -> set[str]:
        return {kind for job, kind in self._running if job == job_id}

    def current(self, job_id: str) -> list[Task]:
        live = {t.id: t for t, _ in self._running.values()}
        return [live.get(t.id, t) for t in self.store.tasks(job_id)]

    async def _run(self, key: tuple[str, str], task: Task, work: Callable[[Progress], Awaitable[str | None]]) -> None:
        def report(message: str, done: int, total: int) -> None:
            task.message, task.done, task.total = message, done, total

        try:
            message = await work(Progress(report))
            task.state, task.message = "done", message or ""
        except asyncio.CancelledError:
            task.state, task.message = "cancelled", "Cancelled."
        except Problem as exc:
            task.state, task.message = "failed", str(exc)
        except Exception:
            log.exception("%s failed", task.kind)
            task.state, task.message = "failed", "Something went wrong in the app. The terminal shows the details."
        finally:
            task.ended_at = now()
            self._running.pop(key, None)
            if self.store.job(task.job_id):  # it can be deleted while the work runs
                self.store.save_task(task)

    async def cancel(self, job_id: str, kind: str | None = None) -> None:
        chosen = [(key, *pair) for key, pair in self._running.items() if key[0] == job_id and kind in (None, key[1])]
        for _, _, running in chosen:
            running.cancel()
        await asyncio.gather(*(running for _, _, running in chosen), return_exceptions=True)
        for key, task, _ in chosen:  # a task that was cancelled before its first step never reached _run
            if self._running.pop(key, None) and self.store.job(job_id):
                self.store.save_task(task.model_copy(update={"state": "cancelled", "message": "Cancelled.", "ended_at": now()}))

    async def close(self) -> None:
        for job_id in {job for job, _ in self._running}:
            await self.cancel(job_id)
