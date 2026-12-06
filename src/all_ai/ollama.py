"""Local Ollama HTTP client."""
from __future__ import annotations

import base64
from pathlib import Path

import httpx

from .safety import SafetyError

OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen-tw:latest"
MAX_TOTAL_BYTES = 2_000_000  # whole input for read_files; larger is refused (200 KB chunks -> about ten summaries at most)
_TIMEOUT = httpx.Timeout(300.0, connect=5.0)
# every way the service can be unreachable: connect/read/write/pool timeouts and connect/read/write/close errors
_UNREACHABLE = (httpx.TimeoutException, httpx.NetworkError)


class OllamaError(Exception):
    """Ollama answered, but with an error (missing model, server failure) - or could not be reached at all."""


class OllamaDown(OllamaError):
    def __init__(self, msg: str = "Ollama 服務沒有回應，請確認 Ollama 已開啟"):
        super().__init__(msg)


def _status_error(r: httpx.Response, model: str | None = None) -> OllamaError:
    try:
        detail = r.json().get("error") or r.text
    except (ValueError, AttributeError):
        detail = r.text
    hint = f"（模型 {model} 不存在？請先執行 ollama pull {model}）" if r.status_code == 404 and model else ""
    return OllamaError(f"Ollama 回應錯誤 {r.status_code}：{str(detail).strip()[:300]}{hint}")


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
    # think=False: Qwen-style models otherwise "think" for minutes first (qwen-tw measured: 59 s vs 0.8 s for a one-word
    # reply, 294 s vs 35 s for a debate summary), which also pushed debate summaries past the read timeout.
    body: dict = {"model": model, "messages": [msg], "stream": False, "think": False}
    if json_mode:
        body["format"] = "json"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
            r = await c.post(f"{OLLAMA_URL}/api/chat", json=body)
    except _UNREACHABLE as e:
        raise OllamaDown() from e
    if r.status_code >= 400:
        raise _status_error(r, model)
    try:
        return r.json()["message"]["content"]
    except (ValueError, KeyError, TypeError) as e:
        raise OllamaError("Ollama 回應格式不符，沒有 message.content") from e


def read_files(files: list[Path], workdir: Path, limit: int = 200_000) -> list[str]:
    limit = max(int(limit), 4)  # a UTF-8 character is up to 4 bytes; a smaller chunk could never advance
    root = Path(workdir).resolve()
    paths: list[Path] = []
    total = 0
    for f in files:
        p = Path(f)
        p = (root / p).resolve() if not p.is_absolute() else p.resolve()
        if not p.is_relative_to(root):
            raise SafetyError(f"檔案不在工作資料夾內：{f}")
        if not p.exists():
            raise SafetyError(f"檔案不存在：{f}")
        if not p.is_file():
            raise SafetyError(f"不是檔案：{f}")
        total += p.stat().st_size
        if total > MAX_TOTAL_BYTES:
            raise SafetyError(f"檔案太大，總量上限 {MAX_TOTAL_BYTES // 1000} KB：{f}")
        paths.append(p)
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in paths]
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


async def summarize_chunks(task: str, chunks: list[str], model: str, images: list[Path] | None = None) -> str:
    if len(chunks) == 1:
        return await ask(task, text=chunks[0], images=images, model=model)
    partial = [await ask(task, text=c, images=images, model=model) for c in chunks]
    return await ask(task + "\n（以下是分段摘要，請合併成一份）", text="\n\n".join(partial), model=model)


async def list_models() -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as c:
            r = await c.get(f"{OLLAMA_URL}/api/tags")
    except _UNREACHABLE as e:
        raise OllamaDown() from e
    if r.status_code >= 400:
        raise _status_error(r)
    try:
        return [m["name"] for m in r.json().get("models", [])]
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise OllamaError("Ollama 回應格式不符，沒有模型清單") from e
