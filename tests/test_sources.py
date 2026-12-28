"""Open-Meteo: irradiance plus the details kept for the archive (cloud cover, sunshine, wind), and the model mean."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import Mock

import aiohttp
import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.noxcast import sources

T = "2026-10-24T{:02d}:00:00+00:00"
HOURLY = {"shortwave_radiation": [0, 300, 400], "direct_normal_irradiance": [0, 500, 600], "diffuse_radiation": [0, 100, 100],
          "temperature_2m": [10, 12, 14], "cloud_cover": [0, 50, 100], "sunshine_duration": [0, 1800, 3600],
          "wind_speed_10m": [2, 4, 6], "wind_direction_10m": [90, 90, 90], "precipitation": [0, 0.2, 1.0],
          "weather_code": [0, 61, 95], "relative_humidity_2m": [80, 70, 60], "cloud_cover_low": [0, 80, 100], "snow_depth": [0.02, 0.04, 0.06]}


def _failure(url: str) -> aiohttp.ClientResponseError:
    request = Mock(real_url=f"{url}?latitude=12.345&longitude=6.789&apikey=SECRET")  # privacy-ok: made-up values
    failure = aiohttp.ClientResponseError(request, (), status=503, message="Service Unavailable")
    assert "latitude" in str(failure) and "SECRET" in str(failure)    # what the error would show on its own
    return failure


def _assert_safe(err: sources.SourceError, host: str) -> None:
    assert str(err) == f"{host} answered 503 Service Unavailable"
    assert err.__suppress_context__                                   # a traceback leaves out the original error


async def test_open_meteo_error_hides_location(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(sources.OPEN_METEO_URL, exc=_failure(sources.OPEN_METEO_URL))
    with pytest.raises(sources.SourceError) as err:
        await sources.async_open_meteo(hass, 12.345, 6.789)
    _assert_safe(err.value, "api.open-meteo.com")


async def test_archive_error_hides_location_and_key(hass: HomeAssistant, aioclient_mock) -> None:
    url = "https://archive.example.test/v1/archive"
    aioclient_mock.get(url, exc=_failure(url))
    day = datetime(2026, 10, 24, tzinfo=timezone.utc)
    with pytest.raises(sources.SourceError) as err:
        await sources.async_archive_temperature(hass, url, 12.345, 6.789, day, day, "SECRET")
    _assert_safe(err.value, "archive.example.test")


async def test_connection_error_names_only_the_host(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(sources.OPEN_METEO_URL, exc=aiohttp.ClientConnectionError("cannot connect"))
    with pytest.raises(sources.SourceError, match="^api.open-meteo.com: ClientConnectionError$"):
        await sources.async_open_meteo(hass, 12.345, 6.789)


def test_bearing_and_wind_mean():
    assert sources._bearing(370) == 10.0 and sources._bearing("?") is None
    mid = sources._mid_wind({0.0: (2.0, 350.0), 3600.0: (4.0, 10.0)})
    speed, direction = mid[0.0]
    assert speed == 3.0 and (direction < 5 or direction > 355)    # vector mean across north, not 180°
    assert 3600.0 not in mid


async def test_open_meteo_details(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(sources.OPEN_METEO_URL, json={"hourly": {"time": [T.format(h)[:16] for h in range(3)], **HOURLY}})
    mean, per_model = await sources.async_open_meteo(hass, 48.0, 8.0, models=["icon_seamless"])
    hours = {dt_util.utc_from_timestamp(w.start).hour: w for w in mean}
    w = hours[1]                                     # 02:00 holds the mean of 01:00-02:00
    assert w.ghi == 400 and w.sun == 1.0 and w.cloud == 75 and w.wind == 5 and w.wind_dir == pytest.approx(90)
    assert hours[0].sun == 0.5 and hours[0].cloud == 25
    assert w.precip == 1.0 and w.code == 95 and w.humidity == 65 and w.low == 90
    assert w.depth == pytest.approx(0.05)                   # snow depth at the middle of the hour
    assert list(per_model) == ["icon_seamless"]


async def test_open_meteo_model_mean(hass: HomeAssistant, aioclient_mock) -> None:
    other = {**HOURLY, "shortwave_radiation": [0, 100, 200], "direct_normal_irradiance": [0, 100, None],
             "wind_direction_10m": [270, 270, 270], "weather_code": [0, 45, 3]}
    aioclient_mock.get(sources.OPEN_METEO_URL, json={"hourly": {
        "time": [T.format(h)[:16] for h in range(3)], **{f"{k}_icon_seamless": v for k, v in HOURLY.items()},
        **{f"{k}_ecmwf_ifs": v for k, v in other.items()}}})
    mean, per_model = await sources.async_open_meteo(hass, 48.0, 8.0, models=["icon_seamless", "ecmwf_ifs"])
    hours = {dt_util.utc_from_timestamp(w.start).hour: w for w in mean}
    assert set(per_model) == {"icon_seamless", "ecmwf_ifs"}
    assert hours[0].ghi == 200 and hours[0].dni == 300 and hours[0].dhi == 100
    assert hours[1].ghi == 300 and hours[1].dni is None      # one model without a split: GHI only
    assert hours[1].wind == 5                                # mean speed; opposite directions leave no direction
    assert hours[1].temp == 13.0
    assert hours[0].code == 61 and hours[1].code == 95       # first model's code, a thunderstorm in any model
    assert hours[0].precip == 0.2 and hours[0].humidity == 75
    assert hours[1].low == 90                                # both models alike


async def test_open_meteo_without_low_cloud_cover(hass: HomeAssistant, aioclient_mock) -> None:
    hourly = {k: v for k, v in HOURLY.items() if k != "cloud_cover_low"}
    aioclient_mock.get(sources.OPEN_METEO_URL, json={"hourly": {"time": [T.format(h)[:16] for h in range(3)], **hourly}})
    mean, _ = await sources.async_open_meteo(hass, 48.0, 8.0, models=["icon_seamless"])
    assert all(w.low is None for w in mean) and any(w.cloud is not None for w in mean)



def test_one_more_weather_day_than_shown():
    from custom_components.noxcast.coordinator import weather_days
    # Open-Meteo's UTC days end before the last local day west of UTC, and east of it after local midnight
    assert weather_days(3) == 8 and weather_days(7) == 8


async def test_previous_runs_give_the_day_ahead_forecast_by_hour(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(sources.PREVIOUS_RUNS_URL, json={"hourly": {
        "time": [T.format(h)[:16] for h in range(3)],
        "shortwave_radiation_previous_day1": [0, 300, 400], "direct_normal_irradiance_previous_day1": [0, 500, 600],
        "diffuse_radiation_previous_day1": [0, 100, 100], "temperature_2m_previous_day1": [10, 12, 14]}})
    day = datetime(2026, 10, 24).date()
    hours = await sources.async_previous_runs(hass, 12.345, 6.789, "ecmwf_ifs", day, day)   # privacy-ok: made up
    params = aioclient_mock.mock_calls[0][1].query
    assert params["models"] == "ecmwf_ifs" and params["start_date"] == params["end_date"] == "2026-10-24"
    assert "shortwave_radiation_previous_day1" in params["hourly"] and "cloud_cover" not in params["hourly"]
    t1 = datetime.fromisoformat(T.format(1)).timestamp()
    second = hours[1]                    # irradiance is the mean of the hour before its time stamp
    assert (second.start, second.ghi, second.dni, second.dhi) == (t1 - 3600, 300.0, 500.0, 100.0)
    assert hours[2].temp == 13.0 and second.cloud is None


@pytest.mark.parametrize(("status", "reason", "limited"), [
    (429, "Minutely API request limit exceeded. Please try again in one minute.", True),
    (400, "Daily API request limit exceeded. Please try again tomorrow.", True),
    (400, "Invalid model 'nonsense'", False),
])
async def test_a_refusal_says_why_and_whether_it_is_the_limit(hass: HomeAssistant, aioclient_mock, status, reason,
                                                              limited) -> None:
    aioclient_mock.get(sources.PREVIOUS_RUNS_URL, status=status, json={"error": True, "reason": reason})
    day = datetime(2026, 10, 24).date()
    with pytest.raises(sources.SourceError) as err:
        await sources.async_previous_runs(hass, 12.345, 6.789, "x", day, day)   # privacy-ok: made up
    assert str(err.value) == f"previous-runs-api.open-meteo.com answered {status} {reason}"
    assert err.value.status == status and err.value.limited is limited and "12.345" not in str(err.value)


async def test_a_refusal_leaves_out_numbers_it_repeats(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(sources.PREVIOUS_RUNS_URL, status=400,
                       json={"error": True, "reason": "Latitude must be in range of -90 to 90. Given: 912.345."})  # privacy-ok
    day = datetime(2026, 10, 24).date()
    with pytest.raises(sources.SourceError) as err:
        await sources.async_previous_runs(hass, 912.345, 6.789, "x", day, day)   # privacy-ok: made up
    assert "912.345" not in str(err.value) and "Given: …" in str(err.value)


async def test_ensemble_runs_per_model(hass: HomeAssistant, aioclient_mock) -> None:
    times = [T.format(h)[:16] for h in range(2)]
    hourly = {"time": times, "shortwave_radiation_icon_seamless_eps": [0, 300],
              "shortwave_radiation_member01_icon_seamless_eps": [0, 200],
              "shortwave_radiation_ecmwf_ifs025_ensemble": [0, 500],
              "shortwave_radiation_member01_ecmwf_ifs025_ensemble": [None, -1]}
    aioclient_mock.get(sources.ENSEMBLE_URL, json={"hourly": hourly})
    runs = await sources.async_ensemble(hass, 48.0, 8.0, ("icon_seamless", "ecmwf_ifs025"))
    first = datetime(2026, 10, 24, 0, tzinfo=timezone.utc).timestamp()     # 01:00 holds the mean of 00:00-01:00
    assert runs["icon_seamless"][first] == [300, 200]
    assert runs["ecmwf_ifs025"][first] == [500, 0]  # negative irradiance is clipped, a missing value left out
    assert runs["ecmwf_ifs025"][first - 3600] == [0]


async def test_archive_weather_reads_temperature_and_snowfall_in_one_request(hass: HomeAssistant, aioclient_mock) -> None:
    url = "https://archive.example.test/v1/archive"
    times = [T.format(h)[:16] for h in range(3)]
    aioclient_mock.get(url, json={"hourly": {"time": times, "temperature_2m": [-2, 0, 2], "snowfall": [0, 1.4, None]}})
    day = datetime(2026, 10, 24, tzinfo=timezone.utc)
    temp, snow = await sources.async_archive_weather(hass, url, 12.345, 6.789, day, day)
    hour = day.timestamp()
    assert temp == {hour: -1.0, hour + 3600: 1.0}                         # the middle of the hour
    assert snow == {hour - 3600: 0.0, hour: 1.4}                          # the sum of the hour before its label
    assert aioclient_mock.mock_calls[0][1].query["hourly"] == "temperature_2m,snowfall"
    aioclient_mock.clear_requests()
    aioclient_mock.get(url, json={"hourly": {"time": times, "temperature_2m": [-2, 0, 2]}})
    assert (await sources.async_archive_weather(hass, url, 12.345, 6.789, day, day))[1] == {}


async def test_archive_without_snowfall_still_gives_the_temperature(hass: HomeAssistant, aioclient_mock) -> None:
    url = "https://archive.example.test/v1/archive"
    times = [T.format(h)[:16] for h in range(2)]
    aioclient_mock.get(url, params={"hourly": "temperature_2m,snowfall"}, status=400,
                       json={"error": True, "reason": "Cannot initialize snowfall"})
    aioclient_mock.get(url, json={"hourly": {"time": times, "temperature_2m": [0, 2]}})
    day = datetime(2026, 10, 24, tzinfo=timezone.utc)
    temp, snow = await sources.async_archive_weather(hass, url, 12.345, 6.789, day, day)
    assert temp == {day.timestamp(): 1.0} and snow == {}


@pytest.mark.parametrize("answer", [{"status": 502, "json": {"reason": "Bad Gateway"}},
                                    {"status": 429, "json": {"reason": "Too many requests"}},
                                    {"exc": aiohttp.ClientConnectionError()},
                                    {"exc": TimeoutError()}])
async def test_an_archive_outage_does_not_drop_the_snowfall(hass: HomeAssistant, aioclient_mock, answer) -> None:
    """The temperature alone would be kept for good, without the snowfall of these hours."""
    url = "https://archive.example.test/v1/archive"
    aioclient_mock.get(url, **answer)
    day = datetime(2026, 10, 24, tzinfo=timezone.utc)
    with pytest.raises((sources.SourceError, TimeoutError)):
        await sources.async_archive_weather(hass, url, 12.345, 6.789, day, day)
    assert len(aioclient_mock.mock_calls) == 1


def test_only_an_outage_is_worth_asking_again():
    assert sources.transient(TimeoutError()) and sources.transient(sources.SourceError("no connection"))
    assert sources.transient(sources.SourceError("bad gateway", 502))
    assert not sources.transient(sources.SourceError("invalid", 400))
    assert not sources.transient(sources.SourceError("limit", 429, True))
    assert not sources.transient(sources.SourceError("limit", 503, True))
    assert not sources.transient(KeyError("hourly"))
