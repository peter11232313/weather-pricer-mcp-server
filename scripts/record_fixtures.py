"""Record real pricer responses as test fixtures (spec 001). Not a test.

Run the pricer jar first (from the pricer repository root, so ``data/pricer`` resolves)::

    java -jar pricer/build/libs/pricer-0.1.0-SNAPSHOT.jar

then ``python scripts/record_fixtures.py [PRICER_URL]``. Each fixture is
``tests/fixtures/<name>.json`` = ``{"method", "path", "request", "status", "body"}``; the body is
the parsed JSON exactly as the pricer sent it.
"""

import json
import sys
from pathlib import Path
from typing import Any

import httpx

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"

JAN_K400: dict[str, Any] = {
    "city": "london",
    "type": "CALL",
    "firstMonth": "2001-01",
    "lastMonth": "2001-01",
    "strikeHddDegC": 400.0,
    "tickGbpPerDegC": 20.0,
    "dailyHddDecimals": 1,
}

CASES: list[tuple[str, str, str, dict[str, Any] | None]] = [
    ("cities", "GET", "/cities", None),
    (
        "price_london_jan_k400_target_ou",
        "POST",
        "/price",
        {
            **JAN_K400,
            "firstSeasonYear": 1991,
            "lastSeasonYear": 2023,
            "targetSeasonYear": 2024,
            "ou": {"paths": 2000, "seed": 42},
        },
    ),
    (
        "price_london_jan_k400_no_target",
        "POST",
        "/price",
        {**JAN_K400, "firstSeasonYear": 1991, "lastSeasonYear": 2023},
    ),
    (
        "backtest_london_jan_2020_2024",
        "POST",
        "/backtest",
        {
            **JAN_K400,
            "firstSeasonYear": 1991,
            "firstTargetSeasonYear": 2020,
            "lastTargetSeasonYear": 2024,
        },
    ),
    (
        "backtest_london_jan_2020_2024_ou",
        "POST",
        "/backtest",
        {
            **JAN_K400,
            "firstSeasonYear": 1991,
            "firstTargetSeasonYear": 2020,
            "lastTargetSeasonYear": 2024,
            "ou": {"paths": 2000, "seed": 42},
        },
    ),
    (
        "backtest_london_jan_2024_single",
        "POST",
        "/backtest",
        {
            **JAN_K400,
            "firstSeasonYear": 1991,
            "firstTargetSeasonYear": 2024,
            "lastTargetSeasonYear": 2024,
        },
    ),
    (
        "error_400_missing_city",
        "POST",
        "/price",
        {k: v for k, v in JAN_K400.items() if k != "city"}
        | {"firstSeasonYear": 1991, "lastSeasonYear": 2023},
    ),
    (
        "error_404_paris",
        "POST",
        "/price",
        {**JAN_K400, "city": "paris", "firstSeasonYear": 1991, "lastSeasonYear": 2023},
    ),
    (
        "error_422_seasons_1985_1995",
        "POST",
        "/price",
        {**JAN_K400, "firstSeasonYear": 1985, "lastSeasonYear": 1995},
    ),
    ("error_405_get_price", "GET", "/price", None),
]


def main(argv: list[str]) -> int:
    """Records every case against the pricer at ``argv[0]`` (default localhost:8080)."""
    base = argv[0].rstrip("/") if argv else "http://127.0.0.1:8080"
    FIXTURES.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=base, timeout=120.0) as client:
        for name, method, path, body in CASES:
            response = client.request(method, path, json=body)
            record = {
                "method": method,
                "path": path,
                "request": body,
                "status": response.status_code,
                "body": response.json(),
            }
            out = FIXTURES / f"{name}.json"
            out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
            print(f"{name}: {response.status_code}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
