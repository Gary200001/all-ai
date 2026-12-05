"""Background job manager: one job at a time per worker, 45 s wait, 600 s hard limit."""
from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import logbook, snapshot
from .config import LOG_DIR
from .safety import looks_like_quota_error, scrub_env
from .workers import WorkerCall, build_argv, parse_output, resolve_command

MAX_ANSWER = 20_000
TRUNC_NOTE = "…(已截斷，完整內容見紀錄檔)"


@dataclass
class JobResult:
    job_id: str
    status: str  # running done failed timeout cancelled quota_exhausted unavailable
    worker: str
    model: str | None = None
    answer: str = ""
    changes: dict = field(default_factory=dict)
    seconds: float = 0.0
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class _Job:
    id: str
    call: WorkerCall
    meta: dict
    task: asyncio.Task | None = None
    proc: asyncio.subprocess.Process | None = None
    cancel_requested: bool = False
    result: JobResult | None = None


async def kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if os.name == "nt":
        await asyncio.to_thread(
            subprocess.run, ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
            capture_output=True, check=False,
        )
    else:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


class JobManager:
    def __init__(self, wait_s: float = 45, hard_timeout_s: float = 600, argv_builder=build_argv,
                 log_dir=LOG_DIR):
        self.wait_s = wait_s
        self.hard_timeout_s = hard_timeout_s
        self.argv_builder = argv_builder
        self.log_dir = log_dir
        self._jobs: dict[str, _Job] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    # ---- public API -------------------------------------------------
    async def submit(self, call: WorkerCall, meta: dict) -> JobResult:
        job = _Job(id=uuid.uuid4().hex[:12], call=call, meta=meta)
        self._jobs[job.id] = job
        job.task = asyncio.create_task(self._run(job))
        return await self._wait(job, self.wait_s)

    async def get_result(self, job_id: str, wait_s: float = 45) -> JobResult:
        job = self._jobs.get(job_id)
        if job is None:
            return JobResult(job_id, "failed", "?", error=f"找不到工作編號 {job_id}")
        return await self._wait(job, wait_s)

    async def cancel(self, job_id: str) -> JobResult:
        job = self._jobs.get(job_id)
        if job is None:
            return JobResult(job_id, "failed", "?", error=f"找不到工作編號 {job_id}")
        if job.result is None:
            job.cancel_requested = True
            if job.proc is not None:
                await kill_tree(job.proc)
            else:
                job.task.cancel()
            await asyncio.wait({job.task}, timeout=15)
        return job.result or self._running(job)

    # ---- internals --------------------------------------------------
    def _running(self, job: _Job) -> JobResult:
        return JobResult(job.id, "running", job.call.worker, job.call.model)

    async def _wait(self, job: _Job, wait_s: float) -> JobResult:
        if job.result is None:
            await asyncio.wait({job.task}, timeout=wait_s)
        return job.result or self._running(job)

    def _lock(self, worker: str) -> asyncio.Lock:
        return self._locks.setdefault(worker, asyncio.Lock())

    async def _run(self, job: _Job) -> None:
        call = job.call
        started = time.perf_counter()
        result = JobResult(job.id, "failed", call.worker, call.model)
        before = None
        try:
            async with self._lock(call.worker):
                started = time.perf_counter()
                before = await asyncio.to_thread(snapshot.take, call.workdir)
                await self._execute(job, result)
        except asyncio.CancelledError:
            result.status = "cancelled"
        except Exception as e:  # never leave a job without a result
            result.status, result.error = "failed", f"{type(e).__name__}: {e}"
        result.seconds = round(time.perf_counter() - started, 2)
        after = await asyncio.to_thread(snapshot.take, call.workdir)
        result.changes = snapshot.diff(before, after)
        full = result.answer
        if len(full) > MAX_ANSWER:
            result.answer = full[:MAX_ANSWER] + TRUNC_NOTE
        self._log(job, result, full)
        job.result = result

    async def _execute(self, job: _Job, result: JobResult) -> None:
        call = job.call
        out_file = _out_path(job)
        argv = self.argv_builder(call, out_file)
        cmd = resolve_command(argv[0])
        if cmd is None:
            result.status, result.error = "unavailable", f"找不到 {call.worker} 指令，請確認已安裝並登入"
            return
        argv = cmd + argv[1:]
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000  # CREATE_NO_WINDOW
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=str(call.workdir), env=scrub_env(dict(os.environ)),
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, creationflags=flags,
            )
        except FileNotFoundError:
            result.status, result.error = "unavailable", f"找不到 {call.worker} 指令，請確認已安裝並登入"
            return
        job.proc = proc
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), self.hard_timeout_s)
        except asyncio.TimeoutError:
            await kill_tree(proc)
            await _reap(proc)
            result.status, result.error = "timeout", f"超過 {int(self.hard_timeout_s)} 秒，已結束"
            return
        except asyncio.CancelledError:
            await kill_tree(proc)
            await _reap(proc)
            raise
        if job.cancel_requested:
            result.status = "cancelled"
            return
        out = out_b.decode("utf-8", errors="replace")
        err = err_b.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            if looks_like_quota_error(out + err):
                result.status, result.error = "quota_exhausted", (err or out).strip()[-500:]
            else:
                result.status, result.error = "failed", (err or out).strip()[-500:]
            return
        result.status = "done"
        result.answer = parse_output(call.worker, out, out_file)
        try:
            out_file.unlink()
        except OSError:
            pass

    def _log(self, job: _Job, r: JobResult, full: str) -> None:
        m = job.meta
        rec = logbook.CallRecord(
            ts=datetime.now().isoformat(timespec="seconds"), brain=m.get("brain"), worker=r.worker,
            model=r.model, tier=m.get("tier"), task_type=m.get("task_type"),
            workdir=str(job.call.workdir), task=job.call.task, status=r.status,
            result_full=full, result_summary=full[:200], changes=r.changes, seconds=r.seconds,
            extra={"job_id": job.id, "error": r.error},
        )
        try:
            logbook.write(rec, self.log_dir)
        except OSError:
            pass


def _out_path(job: _Job) -> Path:

    return Path(tempfile.gettempdir()) / f"all_ai_out_{job.id}.txt"


async def _reap(proc: asyncio.subprocess.Process) -> None:
    try:
        await asyncio.wait_for(proc.communicate(), 5)
    except Exception:
        pass
