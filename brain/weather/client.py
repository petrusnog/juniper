"""The Open-Meteo client: geocoding (a name to a point) and the forecast (ADR-040, item 6).

No key. What leaves the VPS is a place name or a coarse point. The client is **not** logged by
``logged_transport``: it would write the URL, and with it the position, into the log; the tool
logs the outcome only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

import httpx

from brain.config import settings

MAX_NAME: Final = 80
MAX_BODY: Final = 200_000

# WMO weather codes, as Open-Meteo returns them, in Portuguese.
WMO: Final[dict[int, str]] = {
    0: "céu limpo",
    1: "predominantemente limpo",
    2: "parcialmente nublado",
    3: "nublado",
    45: "neblina",
    48: "neblina com geada",
    51: "garoa fraca",
    53: "garoa",
    55: "garoa forte",
    56: "garoa congelante",
    57: "garoa congelante forte",
    61: "chuva fraca",
    63: "chuva",
    65: "chuva forte",
    66: "chuva congelante",
    67: "chuva congelante forte",
    71: "neve fraca",
    73: "neve",
    75: "neve forte",
    77: "grãos de neve",
    80: "pancadas de chuva fracas",
    81: "pancadas de chuva",
    82: "pancadas de chuva fortes",
    85: "pancadas de neve fracas",
    86: "pancadas de neve fortes",
    95: "trovoada",
    96: "trovoada com granizo",
    99: "trovoada com granizo forte",
}


class WeatherError(Exception):
    """A lookup that could not be done. ``message`` is safe to show (no URL, no coordinates)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Place:
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class Day:
    date: str
    summary: str
    low: float
    high: float
    rain_chance: int | None
    rain_mm: float | None


@dataclass(frozen=True)
class Forecast:
    place: str
    summary: str
    temperature: float
    feels_like: float | None
    humidity: int | None
    wind_kmh: float | None
    days: list[Day] = field(default_factory=list)

    def text(self) -> str:
        """The forecast as plain Portuguese lines, for the model and for the morning block."""
        now = f"Agora em {self.place}: {self.summary}, {self.temperature:.0f}°C"
        if self.feels_like is not None:
            now += f" (sensação de {self.feels_like:.0f}°C)"
        if self.humidity is not None:
            now += f", umidade {self.humidity}%"
        if self.wind_kmh is not None:
            now += f", vento {self.wind_kmh:.0f} km/h"
        lines = [now + "."]
        for day in self.days:
            line = f"{day.date}: {day.summary}, mín {day.low:.0f}°C, máx {day.high:.0f}°C"
            if day.rain_chance is not None:
                line += f", chance de chuva {day.rain_chance}%"
            lines.append(line + ".")
        return "\n".join(lines)


def describe_code(code: Any) -> str:
    try:
        return WMO.get(int(code), "tempo indefinido")
    except (TypeError, ValueError):
        return "tempo indefinido"


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


class WeatherClient:
    def __init__(self, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=settings.weather.timeout_seconds,
                transport=self._transport,
                follow_redirects=False,
            )
        return self._client

    async def aclose(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http().get(url, params=params)
            response.raise_for_status()
            if len(response.content) > MAX_BODY:
                raise WeatherError("unavailable", "O serviço de clima respondeu algo inesperado.")
            data = response.json()
        except WeatherError:
            raise
        except httpx.TimeoutException as exc:
            raise WeatherError("timeout", "O serviço de clima não respondeu a tempo.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise WeatherError("unavailable", "O serviço de clima está fora do ar.") from exc
        if not isinstance(data, dict):
            raise WeatherError("unavailable", "O serviço de clima respondeu algo inesperado.")
        return data

    async def geocode(self, name: str) -> Place:
        query = " ".join(name.split())[:MAX_NAME]
        if not query:
            raise WeatherError("no_place", "Diga de qual cidade quer o clima.")
        data = await self._get(
            settings.weather.geocoding_url,
            {"name": query, "count": 1, "language": "pt", "format": "json"},
        )
        results = data.get("results")
        first = results[0] if isinstance(results, list) and results else None
        lat, lon = (
            (_num(first.get(k)) for k in ("latitude", "longitude")) if first else (None, None)
        )
        if first is None or lat is None or lon is None:
            raise WeatherError("not_found", f"Não achei a cidade «{query}».")
        label = str(first.get("name") or query)[:MAX_NAME]
        region = str(first.get("admin1") or "")[:MAX_NAME]
        return Place(f"{label}, {region}" if region and region != label else label, lat, lon)

    async def forecast(self, place: Place, days: int | None = None) -> Forecast:
        count = max(1, min(days or settings.weather.forecast_days, 7))
        data = await self._get(
            settings.weather.forecast_url,
            {
                "latitude": place.latitude,
                "longitude": place.longitude,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                "weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max,precipitation_sum",
                "timezone": "auto",
                "forecast_days": count,
            },
        )
        current = data.get("current")
        temperature = _num(current.get("temperature_2m")) if isinstance(current, dict) else None
        if not isinstance(current, dict) or temperature is None:
            raise WeatherError("unavailable", "O serviço de clima respondeu algo inesperado.")
        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
        dates = daily.get("time") if isinstance(daily.get("time"), list) else []

        def col(key: str, i: int) -> Any:
            values = daily.get(key)
            return values[i] if isinstance(values, list) and i < len(values) else None

        days_out: list[Day] = []
        for i, date in enumerate(dates):
            low, high = _num(col("temperature_2m_min", i)), _num(col("temperature_2m_max", i))
            if low is None or high is None:
                continue
            chance = _num(col("precipitation_probability_max", i))
            days_out.append(
                Day(
                    date=str(date),
                    summary=describe_code(col("weather_code", i)),
                    low=low,
                    high=high,
                    rain_chance=int(chance) if chance is not None else None,
                    rain_mm=_num(col("precipitation_sum", i)),
                )
            )
        humidity = _num(current.get("relative_humidity_2m"))
        return Forecast(
            place=place.name,
            summary=describe_code(current.get("weather_code")),
            temperature=temperature,
            feels_like=_num(current.get("apparent_temperature")),
            humidity=int(humidity) if humidity is not None else None,
            wind_kmh=_num(current.get("wind_speed_10m")),
            days=days_out,
        )
