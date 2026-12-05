from dataclasses import dataclass
import time
import httpx
from sqlalchemy.orm import Session

from sentinel.ai.redact import redact
from sentinel.audit import record
from sentinel.net import make_client

MAX_CONTEXT_CHARS = 12000


class AiUnavailable(RuntimeError):
    """Raised when the internal AI API fails or times out."""


@dataclass
class AiAnswer:
    text: str
    model: str
    ms: float


class AiClient:
    """Client for the internal OpenAI-compatible AI API with redaction, truncation, and audit."""

    def __init__(
        self,
        base_url: str = "",
        model: str = "internal-model",
        api_key: str = "",
        http: httpx.Client | None = None,
        timeout_s: float = 20.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self._http = http or make_client(timeout=timeout_s)
        self.timeout_s = timeout_s

    def complete(
        self,
        purpose: str,
        user: str,
        system: str,
        context: str,
        question: str,
        session: Session | None = None,
    ) -> AiAnswer:
        if not self.base_url:
            raise AiUnavailable("AI API URL not configured")

        clean_ctx = redact(context)
        if len(clean_ctx) > MAX_CONTEXT_CHARS:
            clean_ctx = clean_ctx[: MAX_CONTEXT_CHARS - 12] + " [truncated]"
        clean_q = redact(question)
        prompt = f"Context:\n{clean_ctx}\n\nQuestion: {clean_q}"

        if session is not None:
            record(session, user, f"ai.{purpose}", self.model, {"prompt": prompt})

        t0 = time.perf_counter()
        try:
            resp = self._http.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=self.timeout_s,
            )
            resp.raise_for_status()
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
        except Exception as exc:
            raise AiUnavailable(str(exc)) from exc

        ms = (time.perf_counter() - t0) * 1000.0
        return AiAnswer(text=text, model=self.model, ms=ms)

    def complete_messages(
        self,
        purpose: str = "ask",
        user: str = "system",
        messages: list[dict] | None = None,
        session: Session | None = None,
        hostnames: list[str] | None = None,
    ) -> str:
        if not self.base_url:
            raise AiUnavailable("AI API URL not configured")

        raw_msgs = messages or []
        clean_msgs = [
            {**m, "content": redact(str(m.get("content", "")), hostnames=hostnames)}
            for m in raw_msgs
        ]

        def _total_len(ms: list[dict]) -> int:
            return sum(len(str(m.get("content", ""))) for m in ms)

        # Drop or truncate oldest tool messages first until <= MAX_CONTEXT_CHARS
        while _total_len(clean_msgs) > MAX_CONTEXT_CHARS:
            tool_idxs = [i for i, m in enumerate(clean_msgs) if m.get("role") == "tool" and m.get("content") != "[truncated]"]
            if tool_idxs:
                idx = tool_idxs[0]
                excess = _total_len(clean_msgs) - MAX_CONTEXT_CHARS
                cur = str(clean_msgs[idx]["content"])
                if len(cur) <= excess + 12:
                    clean_msgs[idx] = {**clean_msgs[idx], "content": "[truncated]"}
                else:
                    keep = max(0, len(cur) - excess - 12)
                    clean_msgs[idx] = {**clean_msgs[idx], "content": cur[:keep] + " [truncated]"}
            else:
                last = clean_msgs[-1]
                excess = _total_len(clean_msgs) - MAX_CONTEXT_CHARS
                cur = str(last["content"])
                keep = max(0, len(cur) - excess - 12)
                clean_msgs[-1] = {**last, "content": cur[:keep] + " [truncated]"}
                break

        if session is not None:
            record(session, user, f"ai.{purpose}", self.model, {"messages": clean_msgs})

        try:
            resp = self._http.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "messages": clean_msgs},
                timeout=self.timeout_s,
            )
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"])
        except Exception as exc:
            raise AiUnavailable(str(exc)) from exc
