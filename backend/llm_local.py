"""Drop-in replacement for emergentintegrations LlmChat, backed by the self-hosted Ollama service (no external AI)."""
import json
import os
from dataclasses import dataclass

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://ollama.railway.internal:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:7b")


async def settings_openai_key():
    """OpenAI key entered on the Settings page (stored in app settings), if any."""
    from core import get_settings
    return ((await get_settings()).get("openai_key") or "").strip() or None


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


class CloudChat:
    """Claude (ANTHROPIC_API_KEY) or ChatGPT (OPENAI_API_KEY) for strategy building/backtest AI; falls back to Ollama if no key."""

    def __init__(self, system_message="", openai_key=None):
        self.system, self.max_tokens = system_message, 4000
        self.akey, self.okey = os.environ.get("ANTHROPIC_API_KEY"), openai_key or os.environ.get("OPENAI_API_KEY")
        self.amodel = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")
        self.omodel = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    def with_params(self, max_tokens=None, **_kw):
        self.max_tokens = max_tokens or self.max_tokens
        return self

    async def stream_message(self, message):
        if not (self.akey or self.okey):
            async for ev in LlmChat(system_message=self.system).with_params(max_tokens=self.max_tokens).stream_message(message):
                yield ev
            return
        async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=10)) as c:
            if self.akey and not self.okey:
                r = await c.post("https://api.anthropic.com/v1/messages",
                                 headers={"x-api-key": self.akey, "anthropic-version": "2023-06-01"},
                                 json={"model": self.amodel, "max_tokens": self.max_tokens, "system": self.system,
                                       "messages": [{"role": "user", "content": message.text}]})
                r.raise_for_status()
                j = r.json()
                text = "".join(b.get("text", "") for b in j["content"])
                u = j.get("usage", {})
                usage = Usage(u.get("input_tokens", 0), u.get("output_tokens", 0))
            else:
                r = await c.post("https://api.openai.com/v1/chat/completions",
                                 headers={"Authorization": f"Bearer {self.okey}"},
                                 json={"model": self.omodel, "max_completion_tokens": self.max_tokens,
                                       "messages": [{"role": "system", "content": self.system}, {"role": "user", "content": message.text}]})
                r.raise_for_status()
                j = r.json()
                text = j["choices"][0]["message"]["content"] or ""
                u = j.get("usage", {})
                usage = Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))
        yield TextDelta(text)
        yield StreamDone(usage)
