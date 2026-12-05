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
