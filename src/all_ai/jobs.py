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

from . import liveview, logbook, snapshot
from .config import LOG_DIR
from .safety import looks_like_quota_error, scrub_env
from .winjob import ProcessJob
from .workers import WorkerCall, build_argv, denied_without_answer, parse_output, plan_without_answer, resolve_command

MAX_ANSWER = 20_000
TRUNC_NOTE = "…(已截斷，完整內容見紀錄檔)"
MAX_STREAM = 16_000_000  # bytes kept per output stream: a runaway worker cannot exhaust this server's memory
MAX_CMDLINE = 32_000  # Windows refuses command lines longer than 32,767 characters
PIPE_GRACE_S = 5  # after the CLI is gone, how long to wait for its pipes to drain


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
    pjob: ProcessJob | None = None
    cancel_requested: bool = False
    # queued -> running -> finishing. Only a queued job is ever interrupted with task.cancel(): once a process exists
    # it is ended by killing the process tree, and the job then finishes (and publishes its result) on its own.
    phase: str = "queued"
    result: JobResult | None = None
    finished_at: float = 0.0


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
                 log_dir=LOG_DIR, keep_finished: int = 200, live_dir=None, show=None,
                 window_opener=None):
        self.wait_s = wait_s
        self.hard_timeout_s = hard_timeout_s
        self.argv_builder = argv_builder
        self.log_dir = log_dir
        self.keep_finished = keep_finished
        self.live_dir = liveview.LIVE_DIR if live_dir is None else live_dir  # looked up late so tests can redirect it
        self.show = liveview.show_enabled() if show is None else show
        self.window_opener = window_opener or liveview.open_window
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
        if job.result is None and not job.cancel_requested:  # idempotent: a repeated cancel changes nothing
            job.cancel_requested = True
            if job.phase == "queued":
                job.task.cancel()  # nothing has started yet, so interrupting the wait for the worker's lock is safe
            else:
                await self._kill(job)
        if job.result is None:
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

    async def _kill(self, job: _Job) -> None:
        if job.pjob is not None:
            job.pjob.kill()
        if job.proc is not None:
            await kill_tree(job.proc)

    def _evict(self) -> None:
        done = sorted((j for j in self._jobs.values() if j.result is not None), key=lambda j: j.finished_at)
        for j in done[:max(0, len(done) - self.keep_finished)]:
            del self._jobs[j.id]

    async def _run(self, job: _Job) -> None:
        call = job.call
        started = time.perf_counter()
        result = JobResult(job.id, "failed", call.worker, call.model)
        before = None
        ran = False
        try:
            async with self._lock(call.worker):
                job.phase = "running"
                started = time.perf_counter()
                if job.cancel_requested:
                    result.status = "cancelled"
                else:
                    ran = True
                    before = await asyncio.to_thread(snapshot.take, call.workdir)
                    await self._execute(job, result)
        except asyncio.CancelledError:
            result.status = "cancelled"
        except Exception as e:  # never leave a job without a result
            result.status, result.error = "failed", f"{type(e).__name__}: {e}"
        job.phase = "finishing"
        result.seconds = round(time.perf_counter() - started, 2)
        if ran:
            after = await asyncio.to_thread(snapshot.take, call.workdir)
            result.changes = snapshot.diff(before, after)
        full = result.answer
        if len(full) > MAX_ANSWER:
            result.answer = full[:MAX_ANSWER] + TRUNC_NOTE
        self._log(job, result, full)
        job.result = result
        job.finished_at = time.monotonic()
        self._evict()

    async def _execute(self, job: _Job, result: JobResult) -> None:
        call = job.call
        out_file = _out_path(job)
        pjob = job.pjob = ProcessJob()
        live = None
        t0 = time.perf_counter()
        try:
            argv = self.argv_builder(call, out_file)
            cmd = resolve_command(argv[0])
            if cmd is None:
                result.status, result.error = "unavailable", f"找不到 {call.worker} 指令，請確認已安裝並登入"
                return
            argv = cmd + argv[1:]
            cmdline = len(subprocess.list2cmdline(argv))
            if os.name == "nt" and cmdline > MAX_CMDLINE:
                result.status = "failed"
                result.error = (f"任務文字太長（指令列約 {cmdline} 字，Windows 上限約 {MAX_CMDLINE} 字）："
                                "請把長內容存成檔案放進工作資料夾，任務裡只寫檔名，讓被叫的 AI 自己讀檔")
                return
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
            live = liveview.LiveLog(self.live_dir, job.id, call.worker, call.task, self.show, self.window_opener)
            liveview.prune(self.live_dir)
            job.proc = proc
            pjob.assign(proc.pid)  # from here on every helper the CLI starts belongs to the job
            if job.cancel_requested:  # cancelled while the process was being started
                await self._kill(job)
            out_buf, err_buf = bytearray(), bytearray()
            readers = [asyncio.ensure_future(_drain(proc.stdout, out_buf, "head", live)),
                       asyncio.ensure_future(_drain(proc.stderr, err_buf, "tail", live))]
            try:
                await asyncio.wait_for(_exited(proc), self.hard_timeout_s)
            except asyncio.TimeoutError:
                await self._kill(job)
                await _settle(proc, readers)
                result.status, result.error = "timeout", f"超過 {int(self.hard_timeout_s)} 秒，已結束"
                return
            except asyncio.CancelledError:
                await self._kill(job)
                await _settle(proc, readers)
                raise
            pjob.kill()  # the CLI is done: end any helper it left behind, they could still hold our pipes open
            await _settle(proc, readers)
            if job.cancel_requested:
                result.status = "cancelled"
                return
            out = bytes(out_buf).decode("utf-8", errors="replace")
            err = bytes(err_buf).decode("utf-8", errors="replace")
            if proc.returncode != 0:
                if looks_like_quota_error(out + err):
                    result.status, result.error = "quota_exhausted", (err or out).strip()[-500:]
                else:
                    result.status, result.error = "failed", (err or out).strip()[-500:]
                return
            blocked = denied_without_answer(call.worker, out) or plan_without_answer(call.worker, out)
            if blocked:
                result.status, result.error = "failed", blocked
                return
            result.status = "done"
            result.answer = parse_output(call.worker, out, out_file)
        finally:
            if live is not None:
                live.finish(result.status, time.perf_counter() - t0)
            pjob.close()  # KILL_ON_JOB_CLOSE: nothing the worker started outlives its job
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


async def _drain(stream: asyncio.StreamReader, buf: bytearray, keep: str, live=None) -> None:
    """Read a pipe to its end but keep at most MAX_STREAM bytes: the head of stdout (the answer), the tail of stderr (the error)."""
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            return
        if live is not None:
            live.write(chunk)
        if keep == "head":
            room = MAX_STREAM - len(buf)
            if room > 0:
                buf += chunk[:room]
        else:
            buf += chunk
            if len(buf) > MAX_STREAM:
                del buf[:len(buf) - MAX_STREAM]


async def _exited(proc: asyncio.subprocess.Process) -> None:
    """Return once the process itself has exited. (`proc.wait()` is no use here: asyncio only completes it after every
    pipe has closed too, and a helper the CLI left behind can keep a pipe open for as long as it lives.)"""
    while proc.returncode is None:
        await asyncio.sleep(0.05)


async def _settle(proc: asyncio.subprocess.Process, readers: list[asyncio.Future]) -> None:
    """Let the process finish and its pipes drain; give up on a pipe some surviving helper still holds open."""
    try:
        await asyncio.wait_for(_exited(proc), PIPE_GRACE_S)
    except asyncio.TimeoutError:
        pass
    _, pending = await asyncio.wait(readers, timeout=PIPE_GRACE_S)
    for t in pending:
        t.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
