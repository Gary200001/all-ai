import pytest

from all_ai import server
from all_ai.jobs import JobResult
from all_ai.ollama import OllamaDown


class StubJM:
    def __init__(self):
        self.last = None
        self.meta = None

    async def submit(self, call, meta):
        self.last, self.meta = call, meta
        return JobResult("j1", "done", call.worker, call.model, answer="ok")

    async def get_result(self, job_id, wait_s=45):
        return JobResult(job_id, "done", "claude", answer="r")

    async def cancel(self, job_id):
        return JobResult(job_id, "cancelled", "claude")


@pytest.fixture
def stub(monkeypatch):
    s = StubJM()
    server.set_job_manager(s)
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    yield s
    server.set_job_manager(None)


@pytest.fixture
def wd(tmp_path):
    d = tmp_path / "w"
    d.mkdir()
    return d


async def test_callee_refused(stub, wd, monkeypatch):
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    assert (await server.ask_codex("t", str(wd)))["status"] == "refused"
    assert (await server.get_result("x"))["status"] == "refused"
    assert (await server.cancel("x"))["status"] == "refused"
    assert (await server.ask_ollama("t"))["status"] == "refused"
    assert stub.last is None


async def test_callee_can_list(stub, monkeypatch):
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    monkeypatch.setattr(server, "_check_worker", _fake_check)
    assert "workers" in await server.list_workers()


async def test_bad_workdir_refused(stub):
    r = await server.ask_claude("t", "C:\Windows")
    assert r["status"] == "failed" and "工作資料夾" in r["error"]


async def test_task_type_routes_model(stub, wd):
    from all_ai.config import load_routing

    await server.ask_claude("t", str(wd), task_type="code_impl")
    assert stub.last.model == load_routing()["code_impl"].primary.model or stub.last.model == "sonnet"
    assert stub.last.worker == "claude" and stub.meta["task_type"] == "code_impl"


async def test_explicit_model_and_tier(stub, wd):
    await server.ask_claude("t", str(wd), tier="heavy")
    assert stub.last.model == "opus"
    await server.ask_claude("t", str(wd), tier="light", model="custom")
    assert stub.last.model == "custom"


async def test_allow_write_and_images_passed(stub, wd):
    img = wd / "a.png"
    img.write_bytes(b"x")
    await server.ask_codex("t", str(wd), allow_write=False, images=[str(img)])
    assert stub.last.allow_write is False and stub.last.images == [img]


async def test_missing_image_failed(stub, wd):
    r = await server.ask_codex("t", str(wd), images=[str(wd / "nope.png")])
    assert r["status"] == "failed"


async def test_ollama_files_need_workdir(stub):
    assert (await server.ask_ollama("t", files=["a.txt"]))["status"] == "failed"


async def test_ollama_reads_files_under_workdir(stub, wd, monkeypatch):
    (wd / "a.txt").write_text("內容", "utf-8")
    seen = {}

    async def fake_summarize(task, chunks, model):
        seen["chunks"], seen["model"] = chunks, model
        return "摘要"

    monkeypatch.setattr(server.ollama, "summarize_chunks", fake_summarize)
    r = await server.ask_ollama("摘要", files=["a.txt"], workdir=str(wd))
    assert r["status"] == "done" and r["answer"] == "摘要"
    assert seen["chunks"] == ["內容"] and seen["model"] == "qwen-tw:latest"


async def test_ollama_down_is_clear(stub, monkeypatch):
    async def boom(*a, **k):
        raise OllamaDown()

    monkeypatch.setattr(server.ollama, "ask", boom)
    r = await server.ask_ollama("t", text="x")
    assert r["status"] == "unavailable" and "Ollama 服務沒有回應" in r["error"]


async def test_get_result_and_cancel(stub):
    assert (await server.get_result("j1"))["status"] == "done"
    assert (await server.cancel("j1"))["status"] == "cancelled"


async def _fake_check(name):
    return {"available": True, "reason": None}


async def test_list_workers_shape(stub, monkeypatch):
    monkeypatch.setattr(server, "_check_worker", _fake_check)
    r = await server.list_workers()
    assert set(r["workers"]) == {"claude", "codex", "gemini", "ollama"}
    assert "code_impl" in r["routing"] and len(r["rules"]) == 6 and "pending_survey" in r


async def test_list_workers_marks_missing_cli(stub, monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda n: None if n == "codex" else "C:/x/" + n)

    async def auth(name):
        return {"available": True, "reason": None}

    monkeypatch.setattr(server, "_auth_status", auth)

    async def models():
        return ["qwen-tw:latest"]

    monkeypatch.setattr(server.ollama, "list_models", models)
    r = await server.list_workers()
    assert r["workers"]["codex"]["available"] is False and "找不到" in r["workers"]["codex"]["reason"]
    assert r["workers"]["claude"]["available"] is True


async def test_check_worker_rejects_api_key_login(monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda n: "C:/x/" + n)

    async def run(argv):
        return 0, "Logged in using an API key"

    monkeypatch.setattr(server, "_run_status", run)
    r = await server._check_worker("codex")
    assert r["available"] is False and "API" in r["reason"]


async def test_check_worker_subscription_ok(monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda n: "C:/x/" + n)

    async def run(argv):
        return 0, "Logged in using ChatGPT"

    monkeypatch.setattr(server, "_run_status", run)
    assert (await server._check_worker("codex"))["available"] is True


async def test_check_worker_gemini_unknown_login(monkeypatch):
    monkeypatch.setattr(server.shutil, "which", lambda n: "C:/x/" + n)
    r = await server._check_worker("gemini")
    assert r["available"] is True and r["reason"] == "無法確認登入方式"


async def test_survey_tools_callee_refused(monkeypatch):
    monkeypatch.setenv("ALL_AI_CALLEE", "1")
    assert (await server.survey_decisions())["status"] == "refused"
    assert (await server.apply_survey(["c1"]))["status"] == "refused"


async def test_survey_tools_none_pending(monkeypatch, tmp_path):
    monkeypatch.delenv("ALL_AI_CALLEE", raising=False)
    monkeypatch.setattr(server.survey, "PROJECT_DIR", tmp_path)
    assert (await server.survey_decisions())["choices"] == []
    assert (await server.apply_survey(["c1"]))["status"] == "failed"


async def test_list_workers_reports_pending_survey(stub, monkeypatch, tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "routing.proposed.yaml").write_text("x: 1", "utf-8")
    monkeypatch.setattr(server.survey, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server, "_check_worker", _fake_check)
    assert (await server.list_workers())["pending_survey"].endswith("routing.proposed.yaml")


async def test_check_worker_gemini_looks_for_agy(monkeypatch):
    seen = []
    monkeypatch.setattr(server.shutil, "which", lambda n: seen.append(n) or None)
    r = await server._check_worker("gemini")
    assert seen == ["agy"] and r["available"] is False and "agy" in r["reason"]
