"""Drop-in replacement for emergentintegrations LlmChat, backed by OpenAI ChatGPT."""
import json
import os
from dataclasses import dataclass

import httpx

OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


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
    """ChatGPT (OpenAI) chat with the old LlmChat interface."""

    def __init__(self, api_key=None, session_id=None, system_message="", initial_messages=None):
        self.msgs = list(initial_messages or [])
        if system_message:
            self.msgs.insert(0, {"role": "system", "content": system_message})
        self.model, self.max_tokens = OPENAI_MODEL, None

    def with_model(self, *_args):  # provider/model of the old API are ignored: always the OpenAI model
        return self

    def with_params(self, max_tokens=None, **_kw):
        if max_tokens:
            self.max_tokens = int(max_tokens)
        return self

    async def stream_message(self, message):
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        body = {"model": self.model, "stream": True, "stream_options": {"include_usage": True},
                "messages": self.msgs + [{"role": "user", "content": message.text}]}
        if self.max_tokens:
            body["max_completion_tokens"] = self.max_tokens
        usage = Usage()
        async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10)) as c:
            async with c.stream("POST", "https://api.openai.com/v1/chat/completions",
                                headers={"Authorization": f"Bearer {key}"}, json=body) as r:
                if r.status_code != 200:
                    raise RuntimeError(f"openai {r.status_code}: {(await r.aread())[:200]!r}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    d = json.loads(data)
                    if d.get("usage"):
                        usage = Usage(d["usage"].get("prompt_tokens", 0), d["usage"].get("completion_tokens", 0))
                    for ch in d.get("choices") or []:
                        t = (ch.get("delta") or {}).get("content")
                        if t:
                            yield TextDelta(t)
        yield StreamDone(usage)

    async def send_message(self, message):
        out = []
        async for ev in self.stream_message(message):
            if isinstance(ev, TextDelta):
                out.append(ev.content)
        return "".join(out)


class CloudChat:
    """Claude (ANTHROPIC_API_KEY) or ChatGPT (OPENAI_API_KEY) for strategy building/backtest AI; falls back to ChatGPT-only LlmChat if no key."""

    def __init__(self, system_message=""):
        self.system, self.max_tokens = system_message, 4000
        self.akey, self.okey = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("OPENAI_API_KEY")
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
