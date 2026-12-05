"""Local Ollama HTTP client."""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from .safety import SafetyError

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen-tw:latest"
_TIMEOUT = httpx.Timeout(300.0, connect=5.0)


class OllamaDown(Exception):
    def __init__(self, msg: str = "Ollama 服務沒有回應，請確認 Ollama 已開啟"):
        super().__init__(msg)


async def ask(task: str, text: str | None = None, files: list[Path] | None = None,
              images: list[Path] | None = None, model: str = DEFAULT_MODEL,
              json_mode: bool = False) -> str:
    parts = [task]
    if text:
        parts.append(text)
    for f in files or []:
        parts.append(Path(f).read_text(encoding="utf-8", errors="replace"))
    msg: dict = {"role": "user", "content": "\n\n".join(parts)}
    if images:
        msg["images"] = [base64.b64encode(Path(p).read_bytes()).decode("ascii") for p in images]
    body: dict = {"model": model, "messages": [msg], "stream": False}
    if json_mode:
        body["format"] = "json"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            r = await c.post(f"{OLLAMA_URL}/api/chat", json=body)
            r.raise_for_status()
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        raise OllamaDown() from e
    return r.json()["message"]["content"]


def read_files(files: list[Path], workdir: Path, limit: int = 200_000) -> list[str]:
    root = Path(workdir).resolve()
    texts: list[str] = []
    for f in files:
        p = Path(f)
        p = (root / p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_relative_to(root):
            raise SafetyError(f"檔案不在工作資料夾內：{f}")
        texts.append(p.read_text(encoding="utf-8", errors="replace"))
    data = "\n\n".join(texts).encode("utf-8")
    chunks: list[str] = []
    start = 0
    while start < len(data):
        end = min(start + limit, len(data))
        while end < len(data) and end > start and (data[end] & 0xC0) == 0x80:
            end -= 1  # never split a multi-byte character
        chunks.append(data[start:end].decode("utf-8"))
        start = end
    return chunks or [""]


async def summarize_chunks(task: str, chunks: list[str], model: str) -> str:
    if len(chunks) == 1:
        return await ask(task, text=chunks[0], model=model)
    partial = [await ask(task, text=c, model=model) for c in chunks]
    return await ask(task + "\n（以下是分段摘要，請合併成一份）", text="\n\n".join(partial), model=model)


async def list_models() -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as c:
            r = await c.get(f"{OLLAMA_URL}/api/tags")
            r.raise_for_status()
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as e:
        raise OllamaDown() from e
    return [m["name"] for m in r.json().get("models", [])]
