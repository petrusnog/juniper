"""Structured event log: one JSON object per line, one file per day (T-031).

Events: ``llm_request``, ``llm_response``, ``tool_call``, ``failover``, ``error``,
``memory_recall``, ``timing`` (where a turn or the memory work spent its time),
``embedding``, ``embedding_model_load``, ``connection`` and ``server`` (the WebSocket server).
Secrets are redacted before anything touches the disk. Logging never breaks the app:
an unwritable log directory is silently skipped.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from brain.config import settings

REDACTED = "***"
# The conversation the current task is serving; stamped on every event so one file, shared by all
# the sessions of the day, can still be filtered per conversation (`juniper logs --session`).
_current_session: ContextVar[str] = ContextVar("juniper_log_session", default="")


def bind_session(session_id: str) -> None:
    """Tag the events logged from this task (and the ones it spawns) with ``session_id``."""
    _current_session.set(session_id)


# True while the conversation being served holds personal data of an MCP service (ADR-041).
_private: ContextVar[bool] = ContextVar("juniper_log_private", default=False)


def mark_private(value: bool = True) -> None:
    """The wire log must not keep what this task (and the ones it spawns) sends and receives."""
    _private.set(value)


def is_private() -> bool:
    return _private.get()


def current_session() -> str:
    """The conversation bound to this task ("" when none)."""
    return _current_session.get()


# Longest string value kept verbatim; the rest is cut so one huge tool output cannot flood the log.
MAX_VALUE_CHARS = 2000

_SECRET_KEY = re.compile(
    r"(api[_-]?key|(?<!first_)token(?!s)|secret|password|passwd|authorization|private[_-]?key"
    r"|assertion|device[_-]?code)",
    re.I,
)
_SECRET_VALUE = re.compile(
    r"(gsk_[A-Za-z0-9]{10,}"  # Groq keys
    r"|jsk_[A-Za-z0-9_-]{10,}"  # Juniper client_secret (ADR-027)
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|ya29\.[\w.-]{10,}"  # Google OAuth access token
    r"|AIza[\w-]{20,}"  # Google API key
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$))"
)


# A secret carried in a URL query (`?token=...`, `&code=...`): the key rule only sees dict keys.
_SECRET_QUERY = re.compile(
    r"([?&](?:[\w.-]*[_.-])?"
    r"(?:api[_-]?key|token|secret|password|passwd|auth|authorization|signature|sig|code|key)"
    r"(?:[_.-][\w.-]*)?=)[^&#\s]*",
    re.I,
)


def redact(value: Any, _key: str = "", limit: int = MAX_VALUE_CHARS) -> Any:
    """A JSON-safe copy of ``value``: secrets masked, strings cut at ``limit`` characters."""
    if _key and _SECRET_KEY.search(_key):
        return REDACTED
    if isinstance(value, dict):
        return {str(k): redact(v, str(k), limit) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [redact(v, limit=limit) for v in value]
    if isinstance(value, str):
        text = _mask_known_key(
            _SECRET_VALUE.sub(REDACTED, _SECRET_QUERY.sub(rf"\1{REDACTED}", value))
        )
        if len(text) > limit:
            text = f"{text[:limit]}…[+{len(text) - limit} chars]"
        return text
    if value is None or isinstance(value, bool | int | float):
        return value
    return redact(str(value), limit=limit)


def _mask_known_key(text: str) -> str:
    """Mask the configured provider keys even if they do not match a known pattern."""
    for key in (
        settings.groq_api_key,
        settings.deepinfra_api_key,
        settings.youtube_api_key,
        settings.youtube_client_secret,
        settings.tavily_api_key,
    ):
        secret = key.get_secret_value() if key else ""
        if len(secret) >= 8:
            text = text.replace(secret, REDACTED)
    return text


def _narrate(event: str, record: dict[str, Any]) -> None:
    """Passa o evento ao diário de mensagens (message.log), se houver uma interação em curso."""
    from brain.trace import message_trace  # import tardio: o diário também usa o redact daqui

    if message_trace.active:
        fields = {k: v for k, v in record.items() if k not in ("ts", "run", "event")}
        message_trace.on_event(event, fields)


def _record_activity(event: str, record: dict[str, Any]) -> None:
    """Passa o evento ao registro de atividade (Observabilidade V2), se estiver ligado."""
    from brain.activity.recorder import recorder  # import tardio: o recorder importa este módulo

    if recorder.active:
        recorder.on_event(event, record)


class EventLog:
    """Appends events to ``<directory>/YYYY-MM-DD.jsonl`` (directory resolved lazily)."""

    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory
        self.enabled = True
        # Groups the events of one process run (one CLI invocation or REPL session).
        self.run_id = uuid.uuid4().hex[:8]

    @property
    def directory(self) -> Path:
        if self._directory is not None:
            return self._directory
        if settings.paths is None:
            raise RuntimeError("settings.paths não calculado")
        return settings.paths.logs

    @directory.setter
    def directory(self, value: Path | None) -> None:
        self._directory = value

    def path_for(self, moment: datetime) -> Path:
        return self.directory / f"{moment:%Y-%m-%d}.jsonl"

    def log(self, event: str, *, limit: int = MAX_VALUE_CHARS, **fields: Any) -> None:
        """Append one event. ``limit`` is the string cut (raised for events that carry bodies)."""
        if not self.enabled:
            return
        try:
            now = datetime.now(ZoneInfo(settings.agent.timezone))
            record: dict[str, Any] = {
                "ts": now.isoformat(timespec="milliseconds"),
                "run": self.run_id,
                "event": event,
            }
            session = _current_session.get()
            if session:
                record["session"] = session
            record.update(redact(fields, limit=limit))
            _narrate(event, record)
            line = json.dumps(record, ensure_ascii=False, default=str)
            self.directory.mkdir(parents=True, exist_ok=True)
            # 0600: the log holds what the user said and what the tools returned.
            fd = os.open(self.path_for(now), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            _record_activity(event, record)  # after the legacy line: that log is never delayed
        except Exception:  # noqa: BLE001  (logging must never take the app down)
            return


event_log = EventLog()
