"""Pydantic models mirroring the pricer's JSON exactly (pricer spec 006, amendments C-F).

Field order follows the pricer's DTOs. On the wire names are camelCase (``strikeHddDegC``); in
Python snake_case (``strike_hdd_deg_c``). Every model rejects unknown fields, so a change in the
pricer's API fails loudly instead of being half-read.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from pydantic.alias_generators import to_camel

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
"""``YYYY-MM``, as the pricer parses accrual months."""

Month = Annotated[str, Field(pattern=MONTH_PATTERN)]
"""An accrual month, ``YYYY-MM`` (not a date)."""


class _Wire(BaseModel):
    """Base of the wire models: strict about fields, frozen, camelCase on the wire."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class ContractType(StrEnum):
    """Contract type as the pricer names it."""

    CALL = "CALL"
    PUT = "PUT"
    SWAP = "SWAP"


class Method(StrEnum):
    """Pricing method, in the pricer's order."""

    BURN = "BURN"
    NORMAL = "NORMAL"
    DETRENDED_BURN = "DETRENDED_BURN"
    DETRENDED_NORMAL = "DETRENDED_NORMAL"
    OU = "OU"


class UnavailableReason(StrEnum):
    """Why a configured city has no usable data (``GET /cities``)."""

    NO_DATA = "no_data"
    DATA_ERROR = "data_error"


# --- GET /cities ---------------------------------------------------------------------------


class City(_Wire):
    """One configured city and its data range, or why it has none."""

    city: str
    currency: str
    data_available: bool
    first_day: date | None
    last_day: date | None
    day_count: int | None
    unavailable_reason: UnavailableReason | None


class CitiesResponse(_Wire):
    """Body of GET /cities."""

    cities: list[City]


# --- POST /price ---------------------------------------------------------------------------


class OuRequest(_Wire):
    """The ``ou`` object of a price request; ``paths`` omitted means the pricer's 100,000."""

    paths: int | None = None
    seed: int


class PriceRequest(_Wire):
    """Body of POST /price."""

    city: str
    contract_type: ContractType = Field(alias="type")
    first_month: Month
    last_month: Month
    strike_hdd_deg_c: float
    tick_gbp_per_deg_c: float
    cap_gbp: float | None = None
    daily_hdd_decimals: int | None = None
    base_c: float | None = None
    first_season_year: int
    last_season_year: int
    target_season_year: int | None = None
    ou: OuRequest | None = None


class Season(_Wire):
    """One historical season: its index and payoff."""

    season_year: int
    index_hdd_deg_c: float
    payoff_gbp: float


class Burn(_Wire):
    """Burn analysis result."""

    expected_payoff_gbp: float
    std_error_gbp: float
    payoff_std_dev_gbp: float
    min_payoff_gbp: float
    max_payoff_gbp: float
    mean_index_hdd_deg_c: float


class Normal(_Wire):
    """Normal index-distribution result."""

    expected_payoff_gbp: float
    mean_index_hdd_deg_c: float
    sd_index_hdd_deg_c: float
    season_count: int
    index_skewness: float | None


class DetrendedSeason(_Wire):
    """One season after shifting to the target's trend level."""

    season_year: int
    index_hdd_deg_c: float
    payoff_gbp: float
    season_mean_temp_c: float
    shift_deg_c: float


class Detrended(_Wire):
    """Detrended burn and normal results for the target season."""

    target_season_year: int
    slope_deg_c_per_year: float
    slope_std_err_deg_c_per_year: float
    slope_t_stat: float | None
    slope_significant: bool
    seasons: list[DetrendedSeason]
    burn: Burn
    normal: Normal


class OuYearlyEffect(_Wire):
    """The yearly random effect the OU price used (pricer spec 007 amendment A)."""

    sigma_u_c: float
    season_count: int
    observed_variance_c2: float | None
    ar_implied_variance_c2: float | None


class OuModel(_Wire):
    """The fitted daily OU model."""

    fit_first_day: date
    fit_last_day: date
    day_count: int
    pair_count: int
    ar1_phi: float
    mean_reversion_per_day: float | None
    trend_deg_c_per_year: float
    monthly_sigma_c: list[float]
    residual_lag1_autocorrelation: float | None
    yearly_effect: OuYearlyEffect


class Ou(_Wire):
    """OU Monte Carlo price and its diagnostics."""

    target_season_year: int
    paths: int
    seed: int
    accrual_days: int
    expected_payoff_gbp: float
    std_error_gbp: float
    payoff_std_dev_gbp: float
    min_payoff_gbp: float
    max_payoff_gbp: float
    mean_index_hdd_deg_c: float
    sd_index_hdd_deg_c: float
    index_q05_hdd_deg_c: float
    index_q50_hdd_deg_c: float
    index_q95_hdd_deg_c: float
    model: OuModel
    variance_ratio: float | None
    variance_ratio_within_band: bool


class PriceResponse(_Wire):
    """Body returned by POST /price."""

    city: str
    currency: str
    seasons: list[Season]
    burn: Burn
    normal: Normal
    detrended: Detrended | None
    ou: Ou | None


# --- POST /backtest ------------------------------------------------------------------------


class BacktestOuRequest(_Wire):
    """The ``ou`` object of a backtest request; ``paths`` omitted means the pricer's 20,000."""

    paths: int | None = None
    seed: int


class BacktestRequest(_Wire):
    """Body of POST /backtest."""

    city: str
    contract_type: ContractType = Field(alias="type")
    first_month: Month
    last_month: Month
    strike_hdd_deg_c: float
    tick_gbp_per_deg_c: float
    cap_gbp: float | None = None
    daily_hdd_decimals: int | None = None
    base_c: float | None = None
    first_season_year: int
    first_target_season_year: int
    last_target_season_year: int
    ou: BacktestOuRequest | None = None


class BacktestOu(_Wire):
    """The OU settings a backtest ran with."""

    paths: int
    seed: int


class MethodSummary(_Wire):
    """One method's scores over the targets (errors are forecast minus realised)."""

    method: Method
    target_count: int
    payoff_bias_gbp: float
    payoff_bias_std_error_gbp: float | None
    payoff_rmse_gbp: float
    index_bias_hdd_deg_c: float
    index_bias_std_error_hdd_deg_c: float | None
    inside_count: int
    coverage90: float
    mean_crps_hdd_deg_c: float
    paired_crps_diff_hdd_deg_c: float
    paired_crps_diff_std_error_hdd_deg_c: float | None


class Forecast(_Wire):
    """One method's forecast for one target season, and its score."""

    method: Method
    expected_payoff_gbp: float
    mean_index_hdd_deg_c: float
    sd_index_hdd_deg_c: float
    index_q05_hdd_deg_c: float
    index_q95_hdd_deg_c: float
    crps_hdd_deg_c: float
    inside90: bool


class TargetOutcome(_Wire):
    """One target season: what happened and what each method forecast."""

    season_year: int
    realised_index_hdd_deg_c: float
    realised_payoff_gbp: float
    forecasts: list[Forecast]


class BacktestResponse(_Wire):
    """Body returned by POST /backtest."""

    city: str
    currency: str
    first_season_year: int
    first_target_season_year: int
    last_target_season_year: int
    ou: BacktestOu | None
    summaries: list[MethodSummary]
    targets: list[TargetOutcome]


class BacktestToolResult(_Wire):
    """What ``run_backtest`` returns: the backtest, with ``targets`` only when asked for."""

    city: str
    currency: str
    first_season_year: int
    first_target_season_year: int
    last_target_season_year: int
    ou: BacktestOu | None
    summaries: list[MethodSummary]
    targets: list[TargetOutcome] | None = None

    @model_serializer(mode="wrap")
    def _drop_absent_targets(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if self.targets is None:
            data.pop("targets", None)
        return data


# --- errors --------------------------------------------------------------------------------


class ApiError(_Wire):
    """The pricer's error body."""

    error: str
    message: str
