"""The wake-up alarm tools (ADR-040): ``alarm_set``, ``alarm_list`` and ``alarm_cancel``.

The brain keeps the recurrence; the device fires the alarm. Every change is pushed to the owner's
devices (``alarm.schedule``) through the notifier the chat handler binds, so the device can
reschedule at once. The owner is stamped by the system, never by the arguments.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Final

from brain.auth.context import current_user
from brain.memory.alarms import (
    AlarmError,
    AlarmStore,
    clean_days,
    clean_label,
    clean_time,
    new_alarm,
    public,
)
from brain.memory.errors import MemoryUnavailableError
from brain.tools.base import Locality, Tier, Tool, ToolResult
from brain.tools.registry import register_tool

OFF: Final = "O despertador precisa do MongoDB (memory.session.store: mongo)."
_DAY_NAMES: Final = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")

Notifier = Callable[[str | None], Awaitable[None]]

_store: AlarmStore | None = None
_notify: Notifier | None = None


def bind(store: AlarmStore | None, notify: Notifier | None = None) -> None:
    """Point the tools at the alarm store and at the push to the owner's devices (None unbinds)."""
    global _store, _notify
    _store = store
    _notify = notify


def describe_days(days: list[int]) -> str:
    if not days:
        return "uma vez (na próxima vez que der a hora)"
    if len(days) == 7:
        return "todos os dias"
    return ", ".join(_DAY_NAMES[d] for d in days)


def describe(alarm: dict[str, Any]) -> str:
    """One line for the model and the user: ``a1b2c3d4: 07:00, seg, ter (Academia)``."""
    state = "" if alarm["enabled"] else " [desligado]"
    label = f" ({alarm['label']})" if alarm["label"] else ""
    return f"{alarm['id'][:8]}: {alarm['time']}, {describe_days(alarm['days'])}{label}{state}"


async def _push(owner_id: str | None) -> None:
    """Tell the owner's devices the schedule changed. A failed push never fails the tool."""
    if _notify is None:
        return
    try:
        await _notify(owner_id)
    except Exception:  # noqa: BLE001  (the alarm is saved; the device syncs on its next connect)
        from brain.eventlog import event_log

        event_log.log("error", where="tools.alarms.push")


class _AlarmTool(Tool):
    tier = Tier.WRITE
    locality = Locality.CLOUD
    # Text from the web must not be able to move or cancel the alarm (ADR-038 runs WRITE tools
    # without asking, so this is the guard): after a web read, ask in a new conversation.
    blocked_when_web_read = True
    web_blocked_note = (
        "recusado: nesta conversa você leu a web, e um texto de fora poderia estar tentando "
        "mexer no seu despertador. Peça numa conversa nova."
    )

    @classmethod
    def available(cls) -> bool:
        return _store is not None


@register_tool
class AlarmSet(_AlarmTool):
    name = "alarm_set"
    description = (
        "Cria um alarme de despertar no celular da pessoa, ou muda um que já existe, quando ela "
        "pedir, por exemplo «me acorda às 7 de segunda a sexta» ou «muda o alarme para 6:30». "
        "No horário, o app da Juniper toca uma música e fala frases para acordar. Chame a tool "
        "na hora e diga em uma frase o que ficou marcado; só pergunte o que faltar (que horas? "
        "em quais dias?). Para mudar ou desligar um alarme, passe o id que alarm_list devolveu. "
        "Dias: 0 segunda, 1 terça, 2 quarta, 3 quinta, 4 sexta, 5 sábado, 6 domingo; sem dias, "
        "o alarme toca uma vez."
    )
    parameters = {
        "type": "object",
        "properties": {
            "time": {"type": "string", "description": "Horário no formato HH:MM, 24 horas."},
            "days": {
                "type": "array",
                "items": {"type": "integer", "minimum": 0, "maximum": 6},
                "description": "Dias da semana (0 segunda … 6 domingo). Vazio: uma vez.",
            },
            "label": {"type": "string", "description": "Nome curto opcional (ex.: Academia)."},
            "enabled": {"type": "boolean", "description": "false desliga sem apagar."},
            "id": {"type": "string", "description": "Id de um alarme existente, para mudá-lo."},
        },
        "required": [],
    }

    async def precheck(self, **kwargs: Any) -> ToolResult | None:
        if _store is None:
            return ToolResult(success=False, error=OFF)
        try:
            self._fields(kwargs, creating=not kwargs.get("id"))
        except AlarmError as exc:
            return ToolResult(success=False, error=str(exc))
        return None

    @staticmethod
    def _fields(kwargs: dict[str, Any], *, creating: bool) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        if kwargs.get("time") is not None:
            fields["time"] = clean_time(kwargs["time"])
        elif creating:
            raise AlarmError("Faltou o horário do alarme (HH:MM).")
        if kwargs.get("days") is not None:
            fields["days"] = clean_days(kwargs["days"])
        if kwargs.get("label") is not None:
            fields["label"] = clean_label(kwargs["label"])
        if kwargs.get("enabled") is not None:
            fields["enabled"] = bool(kwargs["enabled"])
        if not creating and not fields:
            raise AlarmError("Diga o que mudar no alarme (horário, dias, nome ou ligado).")
        return fields

    async def run(self, **kwargs: Any) -> ToolResult:
        if _store is None:
            return ToolResult(success=False, error=OFF)
        store, owner = _store, current_user.get()
        try:
            alarm_id = str(kwargs.get("id") or "")
            fields = self._fields(kwargs, creating=not alarm_id)
            if alarm_id:
                saved = await asyncio.to_thread(store.update, owner, alarm_id, fields)
                verb = "Atualizei"
            else:
                document = new_alarm(owner_id=owner, **fields)
                await asyncio.to_thread(store.add, document)
                saved, verb = document, "Marquei"
        except (AlarmError, MemoryUnavailableError) as exc:
            return ToolResult(success=False, error=str(exc))
        await _push(owner)
        info = public(saved)
        return ToolResult(
            success=True, output=f"{verb} o alarme {describe(info)}.", metadata={"alarm": info}
        )


@register_tool
class AlarmList(_AlarmTool):
    name = "alarm_list"
    description = (
        "Lista os alarmes de despertar da pessoa (horário, dias, nome e se está ligado), com o "
        "id de cada um. Use quando ela perguntar quais alarmes tem, e antes de mudar ou "
        "cancelar um."
    )
    parameters = {"type": "object", "properties": {}, "required": []}
    tier = Tier.READ

    async def run(self, **kwargs: Any) -> ToolResult:
        if _store is None:
            return ToolResult(success=False, error=OFF)
        try:
            found = await asyncio.to_thread(_store.list, current_user.get())
        except MemoryUnavailableError as exc:
            return ToolResult(success=False, error=str(exc))
        alarms = [public(a) for a in found]
        if not alarms:
            return ToolResult(
                success=True, output="Nenhum alarme marcado.", metadata={"alarms": []}
            )
        lines = "\n".join(describe(a) for a in alarms)
        return ToolResult(success=True, output=lines, metadata={"alarms": alarms})


@register_tool
class AlarmCancel(_AlarmTool):
    name = "alarm_cancel"
    description = (
        "Cancela (apaga) um alarme de despertar pelo id que alarm_list devolveu, quando a pessoa "
        "pedir, por exemplo «tira o alarme das 7». Para só desligar sem apagar, use alarm_set "
        "com enabled=false. Chame a tool na hora e diga em uma frase o que foi cancelado."
    )
    parameters = {
        "type": "object",
        "properties": {"id": {"type": "string", "description": "Id do alarme (de alarm_list)."}},
        "required": ["id"],
    }

    async def run(self, **kwargs: Any) -> ToolResult:
        if _store is None:
            return ToolResult(success=False, error=OFF)
        owner, alarm_id = current_user.get(), str(kwargs.get("id") or "")
        try:
            found = await asyncio.to_thread(_store.get, owner, alarm_id)
            deleted = found is not None and await asyncio.to_thread(_store.delete, owner, alarm_id)
        except MemoryUnavailableError as exc:
            return ToolResult(success=False, error=str(exc))
        if not deleted or found is None:
            return ToolResult(success=False, error="Não achei esse alarme.")
        await _push(owner)
        return ToolResult(success=True, output=f"Cancelei o alarme {describe(public(found))}.")
