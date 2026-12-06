import json
from pathlib import Path

import httpx
import pytest
import respx

from all_ai import ollama
from all_ai.ollama import OllamaDown, ask, list_models, read_files, summarize_chunks
from all_ai.safety import SafetyError

CHAT = ollama.OLLAMA_URL + "/api/chat"


def _reply(text="好"):
    return httpx.Response(200, json={"message": {"role": "assistant", "content": text}})


@respx.mock
async def test_ask_returns_message():
    respx.post(CHAT).mock(return_value=_reply("好"))
    assert await ask("摘要", text="x") == "好"


@respx.mock
async def test_down_raises_clear_error():
    respx.post(CHAT).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(OllamaDown, match="Ollama 服務沒有回應"):
        await ask("t", text="x")


@respx.mock
async def test_json_mode_sets_format():
    route = respx.post(CHAT).mock(return_value=_reply("{}"))
    await ask("t", text="x", json_mode=True)
    sent = json.loads(route.calls[0].request.content)
    assert sent["format"] == "json" and sent["stream"] is False and sent["model"] == "qwen-tw:latest"


@respx.mock
async def test_images_are_base64(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG")
    route = respx.post(CHAT).mock(return_value=_reply())
    await ask("看圖", images=[img])
    sent = json.loads(route.calls[0].request.content)
    assert sent["messages"][-1]["images"] == ["iVBORw=="]


@respx.mock
async def test_list_models():
    respx.get(ollama.OLLAMA_URL + "/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "qwen-tw:latest"}, {"name": "qwen3.5:9b"}]}))
    assert await list_models() == ["qwen-tw:latest", "qwen3.5:9b"]


@respx.mock
async def test_list_models_down():
    respx.get(ollama.OLLAMA_URL + "/api/tags").mock(side_effect=httpx.ConnectError("x"))
    with pytest.raises(OllamaDown):
        await list_models()


def test_read_files_rejects_outside_workdir(tmp_path):
    with pytest.raises(SafetyError):
        read_files([Path("C:/Windows/win.ini")], tmp_path)


def test_read_files_chunks_over_limit(tmp_path):
    f = tmp_path / "big.txt"
    f.write_text("字" * 100_000, "utf-8")  # 300 KB
    chunks = read_files([f], tmp_path, limit=200_000)
    assert len(chunks) == 2
    assert "".join(chunks) == "字" * 100_000
    assert all(len(c.encode("utf-8")) <= 200_000 for c in chunks)


def test_read_files_single_small_file(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("你好", "utf-8")
    assert read_files([f], tmp_path) == ["你好"]


@respx.mock
async def test_summarize_chunks_map_reduce():
    route = respx.post(CHAT).mock(return_value=_reply("S"))
    assert await summarize_chunks("摘要", ["a", "b"], "qwen-tw:latest") == "S"
    assert route.call_count == 3  # two chunks + one reduce


@respx.mock
async def test_summarize_single_chunk_one_call():
    route = respx.post(CHAT).mock(return_value=_reply("S"))
    await summarize_chunks("摘要", ["a"], "qwen-tw:latest")
    assert route.call_count == 1


# ---- audit fixes (2026-12-06)
@respx.mock
async def test_missing_model_404_is_a_clear_domain_error():
    respx.post(CHAT).mock(return_value=httpx.Response(404, json={"error": "model 'nope' not found"}))
    with pytest.raises(ollama.OllamaError, match="404.*nope|nope.*404"):
        await ask("t", text="x", model="nope")


@respx.mock
async def test_server_500_is_a_domain_error():
    respx.post(CHAT).mock(return_value=httpx.Response(500, text="boom"))
    with pytest.raises(ollama.OllamaError, match="500"):
        await ask("t", text="x")


@respx.mock
@pytest.mark.parametrize("exc", [httpx.WriteTimeout("w"), httpx.PoolTimeout("p"), httpx.WriteError("e"), httpx.ReadError("r")])
async def test_other_transport_errors_mean_ollama_down(exc):
    respx.post(CHAT).mock(side_effect=exc)
    with pytest.raises(OllamaDown):
        await ask("t", text="x")


@respx.mock
async def test_list_models_http_error_is_domain_error():
    respx.get(ollama.OLLAMA_URL + "/api/tags").mock(return_value=httpx.Response(500))
    with pytest.raises(ollama.OllamaError):
        await list_models()


def test_read_files_tiny_limit_terminates(tmp_path):
    (tmp_path / "a.txt").write_text("中文字", "utf-8")
    chunks = read_files([Path("a.txt")], tmp_path, limit=1)
    assert "".join(chunks) == "中文字" and all(chunks)


def test_read_files_refuses_oversized_input(tmp_path):
    (tmp_path / "big.txt").write_bytes(b"a" * (ollama.MAX_TOTAL_BYTES + 1))
    with pytest.raises(SafetyError, match="太大"):
        read_files([Path("big.txt")], tmp_path)


def test_read_files_total_across_files_is_capped(tmp_path):
    half = ollama.MAX_TOTAL_BYTES // 2 + 10
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_bytes(b"a" * half)
    with pytest.raises(SafetyError, match="太大"):
        read_files([Path("a.txt"), Path("b.txt")], tmp_path)


def test_read_files_missing_or_directory_is_safety_error(tmp_path):
    (tmp_path / "d").mkdir()
    with pytest.raises(SafetyError, match="不存在"):
        read_files([Path("nope.txt")], tmp_path)
    with pytest.raises(SafetyError, match="不是檔案"):
        read_files([Path("d")], tmp_path)


@respx.mock
async def test_summarize_chunks_sends_images_with_every_call(tmp_path):
    img = tmp_path / "a.png"
    img.write_bytes(b"\x89PNG")
    route = respx.post(CHAT).mock(return_value=_reply("x"))
    await summarize_chunks("t", ["a", "b"], "m", images=[img])
    sent = [json.loads(c.request.content) for c in route.calls]
    assert len(sent) == 3 and all(s["messages"][-1].get("images") == ["iVBORw=="] for s in sent[:2])
    assert "images" not in sent[2]["messages"][-1]


@respx.mock
async def test_thinking_is_off_so_light_tasks_stay_fast():
    # measured on the real qwen-tw: a trivial prompt took 59 s with thinking on, 0.8 s off; a debate summary 294 s vs 35 s
    route = respx.post(CHAT).mock(return_value=_reply())
    await ask("t", text="x")
    await ask("t", text="x", json_mode=True)
    assert [json.loads(c.request.content)["think"] for c in route.calls] == [False, False]
