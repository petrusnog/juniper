"""Clima pela Open-Meteo (ADR-040, T-252): cliente, tool e posição do aparelho."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from brain.auth.context import current_user
from brain.config import settings
from brain.tools import weather as weather_tools
from brain.tools.base import Tier
from brain.tools.weather import Weather
from brain.weather import LocationStore, WeatherClient, WeatherError, locations

GEO = {
    "results": [{"name": "Recife", "admin1": "Pernambuco", "latitude": -8.05, "longitude": -34.9}]
}
FORECAST = {
    "current": {
        "temperature_2m": 28.4,
        "apparent_temperature": 31.0,
        "relative_humidity_2m": 74,
        "weather_code": 2,
        "wind_speed_10m": 14.2,
    },
    "daily": {
        "time": ["2026-12-18", "2026-12-19"],
        "weather_code": [63, 0],
        "temperature_2m_max": [30.1, 31.0],
        "temperature_2m_min": [24.0, 24.5],
        "precipitation_probability_max": [80, 10],
        "precipitation_sum": [6.2, 0.0],
    },
}


def client_with(handler: Any) -> WeatherClient:
    return WeatherClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def _clean() -> Any:
    locations.clear()
    current_user.set(None)
    yield
    weather_tools.bind(None)
    locations.clear()


def ok_handler(seen: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if "geocoding" in request.url.host:
            return httpx.Response(200, json=GEO)
        return httpx.Response(200, json=FORECAST)

    return handler


def test_the_tool_is_a_read() -> None:
    assert Weather.tier is Tier.READ and Weather.available()


async def test_a_named_city_is_geocoded_and_forecast() -> None:
    seen: list[httpx.Request] = []
    weather_tools.bind(client_with(ok_handler(seen)))
    result = await Weather().run(place="Recife")
    assert result.success
    assert "Recife, Pernambuco" in result.output and "parcialmente nublado" in result.output
    assert "28°C" in result.output and "chance de chuva 80%" in result.output
    assert "chuva" in result.output and "céu limpo" in result.output
    hosts = [r.url.host for r in seen]
    assert hosts == ["geocoding-api.open-meteo.com", "api.open-meteo.com"]
    assert seen[0].url.params["language"] == "pt"


async def test_without_a_city_it_uses_the_device_position() -> None:
    seen: list[httpx.Request] = []
    weather_tools.bind(client_with(ok_handler(seen)))
    locations.set(None, city="Olinda", latitude=-8.0089, longitude=-34.8553)
    result = await Weather().run()
    assert result.success and "Agora em Olinda" in result.output
    assert [r.url.host for r in seen] == ["api.open-meteo.com"]  # no geocoding
    assert seen[0].url.params["latitude"] == "-8.01"  # coarse: two decimals


async def test_without_a_city_nor_a_position_it_asks() -> None:
    weather_tools.bind(client_with(ok_handler()))
    result = await Weather().run()
    assert not result.success and "diga a cidade" in (result.error or "")


async def test_the_position_is_per_owner() -> None:
    weather_tools.bind(client_with(ok_handler()))
    locations.set("ana", city="Recife", latitude=-8.05, longitude=-34.9)
    current_user.set("bruno")
    assert not (await Weather().run()).success
    current_user.set("ana")
    assert (await Weather().run()).success


async def test_unknown_city_and_outages_are_typed_failures() -> None:
    weather_tools.bind(client_with(lambda r: httpx.Response(200, json={})))
    result = await Weather().run(place="Xyzzy")
    assert not result.success and "Não achei" in (result.error or "")

    weather_tools.bind(client_with(lambda r: httpx.Response(503)))
    result = await Weather().run(place="Recife")
    assert not result.success and "fora do ar" in (result.error or "")

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    weather_tools.bind(client_with(boom))
    assert "a tempo" in ((await Weather().run(place="Recife")).error or "")


async def test_a_garbled_forecast_is_an_outage_not_a_crash() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "geocoding" in request.url.host:
            return httpx.Response(200, json=GEO)
        return httpx.Response(200, json={"current": {"temperature_2m": "quente"}})

    weather_tools.bind(client_with(handler))
    assert not (await Weather().run(place="Recife")).success


async def test_the_days_are_capped() -> None:
    seen: list[httpx.Request] = []
    api = client_with(ok_handler(seen))
    place = await api.geocode("Recife")
    await api.forecast(place, 99)
    assert seen[-1].url.params["forecast_days"] == "7"


def test_the_location_store_is_coarse_validated_and_in_memory() -> None:
    store = LocationStore()
    store.set("a", city="  Recife  ", latitude=-8.0543, longitude=-34.8813)
    spot = store.get("a")
    assert spot is not None and (spot.latitude, spot.longitude, spot.city) == (
        -8.05,
        -34.88,
        "Recife",
    )
    store.set("b", city="X", latitude=None, longitude=1.0)
    store.set("c", city="X", latitude=99.0, longitude=1.0)
    assert store.get("b") is None and store.get("c") is None
    assert settings.weather.forecast_days == 3


def test_a_missing_name_is_refused_before_any_request() -> None:
    api = client_with(lambda r: pytest.fail("no request expected"))
    import asyncio

    with pytest.raises(WeatherError):
        asyncio.run(api.geocode("   "))
