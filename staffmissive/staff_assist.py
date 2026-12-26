# Copyright 2026 Roy Woods
"""Staff-side AI assistance: reply *suggestions* and thread summaries for clinicians. OFF by default.

Requires both the deployment switch (STAFFMISSIVE_AI_ENABLED) and the org feature `ai_staff_assist`.
The model gets only the thread messages the requesting staff member can already read (sensitive-labelled
messages are excluded unless the org allows them; attachments are never sent). It has no tools: it cannot
send messages, book appointments, join video visits, or change anything. Output is returned to the
clinician as an AI-labelled draft; sending still goes through the normal reply endpoint and a human.
Pre-send warnings stay rule-based (presend.py) and do not use this module. See docs/AI.md.

Lives at ``staffmissive.staff_assist`` Named ``staff_assist`` so it does not shadow the existing
``staffmissive.ai`` package (MCP access layer + kill switch). See also docs/AI.md.
"""

from __future__ import annotations

import os
import re
from typing import Any, Protocol

import httpx

from .config import Settings

AI_LABEL = "AI-drafted \u2014 review before sending"
SUMMARY_LABEL = "AI-generated summary \u2014 for care team only; verify against the thread"
NEVER = (
    "sends messages",
    "books or changes appointments",
    "joins video visits",
    "infers patient understanding",
    "produces pre-send warnings (those stay rule-based)",
    "drafts dosing instructions",
    "reads attachments",
)

SYSTEM_PROMPT = (
    "You assist a licensed clinician in a patient messaging system. You never talk to the patient directly. "
    "Your text is a draft the clinician will review, edit, and decide whether to send. Be accurate, brief and "
    "kind. Never include medication doses, dosing schedules or instructions to start, stop or change a "
    "medication. Never schedule or promise appointments or video visits. Never claim the patient understood "
    "anything. If the message needs clinical judgment you cannot provide, say what the clinician should check."
)


class AIProviderError(RuntimeError):
    """The configured model endpoint failed or returned an unusable response."""


class Provider(Protocol):
    name: str

    def complete(self, system: str, prompt: str) -> str: ...


class FakeProvider:
    """Deterministic provider for tests (STAFFMISSIVE_AI_PROVIDER=fake; development/test only)."""

    name = "fake"

    def __init__(self, reply: str = "Thanks for your message. I will review this and follow up.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str) -> str:
        self.calls.append((system, prompt))
        return self.reply


def _key(s: Settings) -> str:
    return os.environ.get(s.staffmissive_ai_api_key_env, "") if s.staffmissive_ai_api_key_env else ""


class OpenAICompatibleProvider:
    """Any /v1/chat/completions server: Ollama, llama.cpp, vLLM (local) or a hosted service."""

    name = "openai-compatible"

    def __init__(self, s: Settings) -> None:
        self.s = s

    def complete(self, system: str, prompt: str) -> str:
        key = _key(self.s)
        try:
            r = httpx.post(
                self.s.ai_effective_base_url.rstrip("/") + "/chat/completions",
                json={
                    "model": self.s.staffmissive_ai_model,
                    "temperature": 0.2,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                },
                headers={"Authorization": f"Bearer {key}"} if key else {},
                timeout=self.s.staffmissive_ai_timeout_seconds,
                follow_redirects=False,
            )
            r.raise_for_status()
            data: dict[str, Any] = r.json()
            return str(data["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIProviderError("model endpoint error") from exc


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, s: Settings) -> None:
        self.s = s

    def complete(self, system: str, prompt: str) -> str:
        try:
            r = httpx.post(
                self.s.ai_effective_base_url.rstrip("/") + "/messages",
                json={
                    "model": self.s.staffmissive_ai_model,
                    "max_tokens": 1000,
                    "system": system,
                    "messages": [{"role": "user", "content": prompt}],
                },
                headers={"x-api-key": _key(self.s), "anthropic-version": "2023-06-01"},
                timeout=self.s.staffmissive_ai_timeout_seconds,
                follow_redirects=False,
            )
            r.raise_for_status()
            data: dict[str, Any] = r.json()
            return "".join(str(b.get("text", "")) for b in data["content"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise AIProviderError("model endpoint error") from exc


def make_provider(s: Settings) -> Provider:
    if s.staffmissive_ai_provider == "fake":
        return FakeProvider()
    if s.staffmissive_ai_provider == "anthropic":
        return AnthropicProvider(s)
    return OpenAICompatibleProvider(s)


# Rule-based check for dosing language in AI output (locked minimum `no_ai_drafted_dosing`).
_DOSE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|\u00b5g|g|ml|mL|cc|units?|iu|tablets?|tabs?|capsules?|caps?|puffs?|drops?|"
    r"patch(?:es)?)\b"
    r"|\b(?:once|twice|three times|four times)\s+(?:a|per)\s+day\b|\b(?:bid|tid|qid|qd|qhs|prn|q\d+h)\b"
    r"|\b(?:increase|decrease|double|halve|reduce|raise|lower|stop|start|skip|take)\b[^.?!\n]{0,40}"
    r"\b(?:dose|dosage|medication|medicine|pill|tablet|insulin)\b",
    re.IGNORECASE,
)


def contains_dosing(text: str) -> bool:
    return bool(_DOSE.search(text))


def status_log_line(s: Settings) -> str:
    if not s.staffmissive_ai_enabled:
        return "ai_features=disabled (default; set STAFFMISSIVE_AI_ENABLED=true and enable org feature ai_staff_assist)"
    where = "local" if s.ai_endpoint_is_local else "hosted (BAA required for PHI)"
    return (
        f"ai_features=ENABLED staff_side_only provider={s.staffmissive_ai_provider} "
        f"model={s.staffmissive_ai_model} endpoint={where}"
    )


def build_prompt(kind: str, transcript: list[tuple[str, str]], instruction: str = "") -> str:
    lines = "\n".join(f"[{who}] {text}" for who, text in transcript)
    if kind == "summary":
        head = (
            "Summarize this patient message thread for the care team in 3-6 short bullet points: the patient's "
            "concerns, what staff already said, and open questions. Do not add facts."
        )
    else:
        head = "Draft a reply from the clinician to the patient's most recent message. Return only the reply text."
    extra = f"\nClinician instruction: {instruction}" if instruction else ""
    return f"{head}{extra}\n\nThread:\n{lines}"
