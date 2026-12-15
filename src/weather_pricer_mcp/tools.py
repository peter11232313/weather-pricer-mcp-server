"""The MCP tools: thin, typed wrappers that pass the pricer's numbers through unchanged.

Every number a tool returns is the pricer's own value; the tools only map arguments to the
pricer's request and choose what to return (spec 001, "numbers rule").
"""

from importlib.resources import files
from typing import Annotated, Literal

from pydantic import Field

from weather_pricer_mcp.client import PricerApi
from weather_pricer_mcp.errors import InvalidToolArguments
from weather_pricer_mcp.retrieval.passages import DocsSearch, SearchResult
from weather_pricer_mcp.schemas import (
    MONTH_PATTERN,
    BacktestOuRequest,
    BacktestRequest,
    BacktestToolResult,
    CitiesResponse,
    ContractType,
    OuRequest,
    PriceRequest,
    PriceResponse,
)

City = Annotated[str, Field(description="City name as listed by list_cities, e.g. 'london'.")]
ContractKind = Annotated[
    Literal["call", "put", "swap"],
    Field(description="call pays above the strike, put below it, swap pays index minus strike."),
]
FirstMonth = Annotated[
    str,
    Field(
        pattern=MONTH_PATTERN,
        description="First accrual month, YYYY-MM; the year is a template, e.g. 2001-01.",
    ),
]
LastMonth = Annotated[
    str,
    Field(
        pattern=MONTH_PATTERN,
        description="Last accrual month, YYYY-MM; e.g. 2002-03 for a Nov-Mar season.",
    ),
]
Strike = Annotated[float, Field(description="Strike in HDD index points, °C·day.")]
Tick = Annotated[float, Field(description="Payout per index point, GBP per °C·day.")]
CapGbp = Annotated[float | None, Field(description="Payout cap in GBP; omit for uncapped.")]
Decimals = Annotated[
    int | None, Field(description="Round each daily HDD to this many decimals, as the contract.")
]
BaseC = Annotated[float | None, Field(description="HDD base temperature, °C; omit for 18.")]
OuPaths = Annotated[
    int | None, Field(description="OU Monte Carlo paths; needs ou_seed; omit for the default.")
]
OuSeed = Annotated[
    int | None, Field(description="Random seed for the OU simulation; giving it requests OU.")
]

DocsQuery = Annotated[
    str,
    Field(
        min_length=1,
        description="What to look for, in words, e.g. 'why Heathrow, not the nearest grid cell'.",
    ),
]
TopK = Annotated[
    int, Field(ge=1, le=8, description="How many passages to return, 1 to 8; default 4.")
]


class DocsTools:
    """The ``search_docs`` tool (spec 005), served only when the server has a docs index."""

    def __init__(self, docs: DocsSearch) -> None:
        """Binds the tool to a docs index.

        Args:
            docs: The index (real or fake).
        """
        self._docs = docs

    async def search_docs(self, query: DocsQuery, top_k: TopK = 4) -> SearchResult:
        """Search the pricer's design documents for passages that answer a "why" or "how" question.

        The documents are the pricer's README, architecture, design decisions and specs, and the
        methods text. Use this for questions about why the pricer works the way it does (e.g. why a
        city's value is taken at its settlement station, how seasons are labelled, whether HDD is
        rounded). Passages come back verbatim, best match first, each with its source file and
        heading: answer from them and name the source. Prices and other figures for a contract come
        from price_contract and run_backtest, never from these passages.
        """
        return SearchResult(passages=await self._docs.search(query, top_k))


class PricerTools:
    """The four tools of spec 001, bound to a `PricerApi`."""

    def __init__(self, api: PricerApi) -> None:
        """Creates the tools.

        Args:
            api: The pricer (real or fake).
        """
        self._api = api

    async def list_cities(self) -> CitiesResponse:
        """List the cities the pricer can price, with each city's data range.

        Call this first to pick a valid city and a season window inside its data range
        (firstDay..lastDay). A city with dataAvailable false cannot be priced; its
        unavailableReason says why (no_data or data_error).

        Returns:
            The configured cities, sorted by name.
        """
        return await self._api.list_cities()

    async def price_contract(
        self,
        city: City,
        contract_type: ContractKind,
        first_month: FirstMonth,
        last_month: LastMonth,
        strike_hdd_deg_c: Strike,
        tick_gbp_per_deg_c: Tick,
        first_season_year: Annotated[int, Field(description="First historical season used.")],
        last_season_year: Annotated[int, Field(description="Last historical season used.")],
        cap_gbp: CapGbp = None,
        daily_hdd_decimals: Decimals = None,
        base_c: BaseC = None,
        target_season_year: Annotated[
            int | None,
            Field(
                description="Season to price with detrending (and OU); must be after "
                "last_season_year for a forecast. Omit for burn and normal only."
            ),
        ] = None,
        ou_paths: OuPaths = None,
        ou_seed: OuSeed = None,
    ) -> PriceResponse:
        """Price an HDD weather contract with every method the pricer has.

        Returns the expected payoff in GBP (undiscounted, no risk loading) from burn and normal,
        plus detrended burn and normal when target_season_year is given, plus the OU daily
        simulation when ou_seed is given. Units are in the field names (Gbp, HddDegC). Quote the
        numbers as returned; call describe_methods to explain them.

        Returns:
            The pricer's response, unchanged.

        Raises:
            InvalidToolArguments: If ou_paths is given without ou_seed.
        """
        request = PriceRequest(
            city=city,
            contract_type=ContractType(contract_type.upper()),
            first_month=first_month,
            last_month=last_month,
            strike_hdd_deg_c=strike_hdd_deg_c,
            tick_gbp_per_deg_c=tick_gbp_per_deg_c,
            cap_gbp=cap_gbp,
            daily_hdd_decimals=daily_hdd_decimals,
            base_c=base_c,
            first_season_year=first_season_year,
            last_season_year=last_season_year,
            target_season_year=target_season_year,
            ou=_ou(ou_paths, ou_seed, OuRequest),
        )
        return await self._api.price(request)

    async def run_backtest(
        self,
        city: City,
        contract_type: ContractKind,
        first_month: FirstMonth,
        last_month: LastMonth,
        strike_hdd_deg_c: Strike,
        tick_gbp_per_deg_c: Tick,
        first_season_year: Annotated[
            int, Field(description="First training season of every target.")
        ],
        first_target_season_year: Annotated[
            int, Field(description="First season to forecast; at least 10 after the first.")
        ],
        last_target_season_year: Annotated[int, Field(description="Last season to forecast.")],
        cap_gbp: CapGbp = None,
        daily_hdd_decimals: Decimals = None,
        base_c: BaseC = None,
        ou_paths: OuPaths = None,
        ou_seed: OuSeed = None,
        include_targets: Annotated[
            bool,
            Field(description="Also return every target season's forecasts (large); default off."),
        ] = False,
    ) -> BacktestToolResult:
        """Run a walk-forward backtest of the five pricing methods.

        Each target season is forecast using only the seasons before it, then scored against
        what happened. Returns per-method summaries (bias, RMSE, 90% coverage, CRPS, paired
        CRPS difference against DETRENDED_NORMAL); per-target detail only with include_targets.
        OU runs when ou_seed is given (paths times targets is capped by the pricer). Can take
        tens of seconds.

        Returns:
            The pricer's backtest, unchanged, with targets only when asked for.

        Raises:
            InvalidToolArguments: If ou_paths is given without ou_seed.
        """
        request = BacktestRequest(
            city=city,
            contract_type=ContractType(contract_type.upper()),
            first_month=first_month,
            last_month=last_month,
            strike_hdd_deg_c=strike_hdd_deg_c,
            tick_gbp_per_deg_c=tick_gbp_per_deg_c,
            cap_gbp=cap_gbp,
            daily_hdd_decimals=daily_hdd_decimals,
            base_c=base_c,
            first_season_year=first_season_year,
            first_target_season_year=first_target_season_year,
            last_target_season_year=last_target_season_year,
            ou=_ou(ou_paths, ou_seed, BacktestOuRequest),
        )
        result = await self._api.backtest(request)
        return BacktestToolResult(
            city=result.city,
            currency=result.currency,
            first_season_year=result.first_season_year,
            first_target_season_year=result.first_target_season_year,
            last_target_season_year=result.last_target_season_year,
            ou=result.ou,
            summaries=result.summaries,
            targets=result.targets if include_targets else None,
        )

    async def describe_methods(self) -> str:
        """Explain the five pricing methods and how to read prices and backtests.

        Covers burn, normal, detrended burn, detrended normal and OU, the variance ratio and
        yearly effect, and the backtest measures (bias, CRPS, coverage, paired difference).

        Returns:
            Markdown text.
        """
        return read_methods_text()


def read_methods_text() -> str:
    """The packaged ``methods.md``: what ``describe_methods`` returns, readable without a pricer.

    Returns:
        Markdown text.
    """
    return files("weather_pricer_mcp").joinpath("methods.md").read_text(encoding="utf-8")


def _ou[T: (OuRequest, BacktestOuRequest)](
    paths: int | None, seed: int | None, model: type[T]
) -> T | None:
    """Builds the ``ou`` object: sent only when a seed is given (the pricer requires one)."""
    if seed is None:
        if paths is not None:
            raise InvalidToolArguments(
                f"ou_paths ({paths}) needs ou_seed: the OU simulation requires a seed"
            )
        return None
    return model(paths=paths, seed=seed)
