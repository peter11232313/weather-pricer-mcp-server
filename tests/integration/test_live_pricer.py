"""Spec 001 AC9: the tools against a running pricer.

Run the pricer jar (from the pricer repository root, so ``data/pricer`` resolves)::

    java -jar pricer/build/libs/pricer-0.1.0-SNAPSHOT.jar

then ``PRICER_URL=http://127.0.0.1:8080 pytest -q -m integration``. Skipped when ``PRICER_URL``
is unset or ``GET /health`` does not answer 200.
"""

import os

import httpx
import pytest

from weather_pricer_mcp.client import HttpPricerClient
from weather_pricer_mcp.config import Settings
from weather_pricer_mcp.tools import PricerTools

pytestmark = pytest.mark.integration

# London Jan K400, 1991-2023, target 2024 (spec 001 AC9), as the pricer's own wire JSON.
LONDON_JAN_K400_WIRE = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "dailyHddDecimals": 1,
    "firstSeasonYear": 1991,
    "lastSeasonYear": 2023,
    "targetSeasonYear": 2024,
}


@pytest.fixture
def pricer_url() -> str:
    url = os.environ.get("PRICER_URL")
    if not url:
        pytest.skip("PRICER_URL is not set")
    url = url.rstrip("/")
    try:
        health = httpx.get(f"{url}/health", timeout=2.0)
    except httpx.HTTPError as exc:
        pytest.skip(f"pricer not reachable at {url}: {exc}")
    if health.status_code != 200:
        pytest.skip(f"pricer at {url} answered GET /health with {health.status_code}")
    return url


@pytest.fixture
def tools(pricer_url: str) -> PricerTools:
    return PricerTools(HttpPricerClient(Settings.from_env({"PRICER_URL": pricer_url})))


@pytest.mark.anyio
async def test_live_list_cities_includes_london(tools: PricerTools) -> None:
    result = await tools.list_cities()

    assert "london" in {c.city for c in result.cities}


@pytest.mark.anyio
async def test_live_price_contract_burn_equals_direct_pricer_response(
    pricer_url: str, tools: PricerTools
) -> None:
    async with httpx.AsyncClient(base_url=pricer_url, timeout=60.0) as http:
        direct = await http.post("/price", json=LONDON_JAN_K400_WIRE)
    assert direct.status_code == 200, direct.text

    result = await tools.price_contract(
        city="london",
        contract_type="call",
        first_month="2001-01",
        last_month="2001-01",
        strike_hdd_deg_c=400.0,
        tick_gbp_per_deg_c=20.0,
        daily_hdd_decimals=1,
        first_season_year=1991,
        last_season_year=2023,
        target_season_year=2024,
    )

    dumped = result.model_dump(mode="json")
    assert dumped["burn"] == direct.json()["burn"]
    assert dumped["normal"] == direct.json()["normal"]
