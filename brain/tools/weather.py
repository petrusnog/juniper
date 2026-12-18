"""The tool ``weather`` (ADR-040, item 6): weather and forecast, always from Open-Meteo.

Read-only and in the brain (``CLOUD``). Without a place in the request it uses where the owner's
device last said it was; without that it asks for a city instead of guessing.
"""

from __future__ import annotations

from typing import Any

from brain.auth.context import current_user
from brain.config import settings
from brain.eventlog import event_log
from brain.tools.base import Locality, Tier, Tool, ToolResult
from brain.tools.registry import register_tool
from brain.weather import WeatherClient, WeatherError, locations
from brain.weather.client import Place

NO_PLACE = (
    "Não sei onde você está: diga a cidade (ou abra o app da Juniper no celular para ela saber)."
)

_client: WeatherClient | None = None


def bind(client: WeatherClient | None) -> None:
    """Point the tool at a client (``None`` goes back to a fresh one on next use)."""
    global _client
    _client = client


def client() -> WeatherClient:
    global _client
    if _client is None:
        _client = WeatherClient()
    return _client


async def close() -> None:
    global _client
    current, _client = _client, None
    if current is not None:
        await current.aclose()


async def forecast_text(place: str | None, days: int | None = None) -> str:
    """The forecast for ``place`` (a name) or for the owner's device. Raises ``WeatherError``."""
    api = client()
    if place and place.strip():
        spot = await api.geocode(place)
    else:
        known = locations.get(current_user.get())
        if known is None:
            raise WeatherError("no_place", NO_PLACE)
        spot = Place(known.city or "onde você está", known.latitude, known.longitude)
    return (await api.forecast(spot, days)).text()


@register_tool
class Weather(Tool):
    name = "weather"
    description = (
        "Clima e previsão do tempo (temperatura, chuva, vento, próximos dias) pela Open-Meteo. "
        "Use SEMPRE que a pessoa perguntar do clima, do tempo, se vai chover, se precisa de "
        "guarda-chuva ou agasalho; nunca responda isso de cabeça. Sem cidade no pedido, deixe "
        "'place' vazio: a tool usa onde o celular dela está. Só passe 'place' se ela citar uma "
        "cidade."
    )
    parameters = {
        "type": "object",
        "properties": {
            "place": {"type": "string", "description": "Nome da cidade; vazio = onde ela está."},
            "days": {
                "type": "integer",
                "minimum": 1,
                "maximum": 7,
                "description": "Quantos dias de previsão (padrão 3).",
            },
        },
        "required": [],
    }
    tier = Tier.READ
    locality = Locality.CLOUD

    @classmethod
    def available(cls) -> bool:
        return settings.weather.enabled

    async def run(self, **kwargs: Any) -> ToolResult:
        days = kwargs.get("days")
        try:
            text = await forecast_text(
                str(kwargs.get("place") or ""), days if isinstance(days, int) else None
            )
        except WeatherError as exc:
            event_log.log("weather", action="lookup", ok=False, code=exc.code)
            return ToolResult(success=False, error=exc.message)
        event_log.log("weather", action="lookup", ok=True)
        return ToolResult(success=True, output=text)
