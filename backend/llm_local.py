"""Drop-in replacement for emergentintegrations LlmChat, backed by the self-hosted Ollama service (no external AI)."""
import json
import os
from dataclasses import dataclass

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama.railway.internal:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")


@dataclass
class UserMessage:
    text: str


@dataclass
class TextDelta:
    content: str


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class StreamDone:
    usage: Usage | None = None


class LlmChat:
    def __init__(self, api_key=None, session_id=None, system_message="", initial_messages=None):
        self.msgs = list(initial_messages or [])
        if system_message:
            self.msgs.insert(0, {"role": "system", "content": system_message})
        self.model, self.options = OLLAMA_MODEL, {}

    def with_model(self, *_args):  # provider/model of the old API are ignored: always the Ollama model
        return self

    def with_params(self, max_tokens=None, **_kw):
        if max_tokens:
            self.options["num_predict"] = int(max_tokens)
        return self

    async def stream_message(self, message):
        body = {"model": self.model, "stream": True, "options": self.options,
                "messages": self.msgs + [{"role": "user", "content": message.text}]}
        usage = Usage()
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as c:
            async with c.stream("POST", f"{OLLAMA_URL}/api/chat", json=body) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"ollama {r.status_code}: {(await r.aread())[:200]!r}")
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    t = (d.get("message") or {}).get("content")
                    if t:
                        yield TextDelta(t)
                    if d.get("done"):
                        usage = Usage(d.get("prompt_eval_count", 0), d.get("eval_count", 0))
        yield StreamDone(usage)

    async def send_message(self, message):
        out = []
        async for ev in self.stream_message(message):
            if isinstance(ev, TextDelta):
                out.append(ev.content)
        return "".join(out)
