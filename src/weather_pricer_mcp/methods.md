# How the pricer prices an HDD contract, and how to read the results

An HDD (heating degree day) index sums max(0, base − daily mean temperature) over the contract's
accrual days, in °C·day (base 18 °C unless the contract says otherwise; each day's HDD may be
rounded to `dailyHddDecimals` as the contract says). A call pays tick × max(0, index − strike), a
put tick × max(0, strike − index), a swap tick × (index − strike). An optional cap limits the
payout, not the index: min(cap, …) for calls and puts, and the range −cap…+cap for a swap.
Payoffs are for the long side, in the `currency` the response names.

All prices below are **expected payoffs**: undiscounted, with no risk loading. They are not
quotes. Take them from the pricer exactly: do not recompute, round, discount, add a risk loading,
or average them across methods.

## The five methods

- **Burn (BURN):** the average payoff the contract would have had in each historical season of the
  window. It makes no distributional assumption, but it treats each past season as an equally
  likely outcome for the target, so it ignores the warming trend and its tails are only as wide as
  the seasons in the window. `stdErrorGbp` (payoff sd / √n) covers only the spread of those past
  payoffs.
- **Normal (NORMAL):** a normal distribution fitted to the historical season indices (mean and sd),
  priced in closed form. The fitted σ is itself uncertain (about ±25% with 10 seasons) and the
  price does not include that. `indexSkewness` (G1) > 0 means a long tail of cold seasons, so the
  normal underprices far out-of-the-money calls (and overprices such puts); G1 < 0 the reverse. Its
  standard error is about √(6/n) (0.77 at 10 seasons, 0.45 at 30, 0.43 at 33), so only |G1| above
  about 1 says much.
- **Detrended burn (DETRENDED_BURN):** burn after shifting every past season to the temperature
  level the fitted linear trend predicts for the target season. Only present when a
  `targetSeasonYear` is given. `slopeSignificant` means |`slopeTStat`| ≥ 2, a rule of thumb, not
  p < 0.05 (at 10 seasons |t| = 2 is about p = 0.08). When it is false the shift is mostly noise,
  and a difference between plain and detrended prices may mean nothing. The detrended standard
  errors leave out the slope's own uncertainty.
- **Detrended normal (DETRENDED_NORMAL):** the normal fitted to the detrended indices. The
  backtest's reference method for paired comparisons.
- **OU (Ornstein–Uhlenbeck daily simulation):** a daily temperature model (seasonal mean with one
  linear trend, AR(1) anomalies with a monthly volatility, plus a yearly random effect that lets a
  whole season run cold or warm) simulated many times; the price is the average simulated payoff.
  Present only when `ou` is requested with a `targetSeasonYear`.
  - `stdErrorGbp` is Monte Carlo noise only, not model uncertainty: about ±2 `stdErrorGbp` is the
    95% band for simulation noise; another seed moves the price by about one standard error, and
    the same seed gives the same result on the same JVM.
  - The fitted parameters are treated as exact, including the temperature trend extrapolated to
    the target season and σ_U. σ_U is itself uncertain: the observed season variance has a
    standard error of about √(2/(n−1)) of its value (about 25% with 30 seasons). On London
    Nov–Mar that puts σ_U at roughly 0.26–0.64 °C around 0.49 °C at ±1 SE. For the London
    Nov–Mar 2024 call, strike 1,800, £20 a point, fitted on 1991–2023 (OU about £573), that range
    of σ_U moves the price to roughly £450 to £680, far more than `stdErrorGbp`. A small σ_U is
    relatively even less certain, and σ_U tends to be estimated low. σ_U widens the spread but
    barely moves an uncapped swap's expected payoff (only through days near the 18 °C base, where
    the daily HDD bends).
  - OU starts each path from the long-run distribution, so it does not use days of the season
    already observed.
  - OU uses one trend for all months, fitted on daily temperatures over calendar years; the
    detrended methods fit their own trend to the contract's months. The two can differ, so OU's
    index mean and price can sit well apart from the others (London January 2024 call, strike 400,
    £20 a point: OU about £347 at the default 100,000 paths, or £362 ± £11 at 2,000 paths with
    seed 42, against £460 to £470 for the other methods). Explain this as a difference between
    the trend fits, not as an error, and do not average the methods. For a season crossing the
    year end, the OU fit stops on 31 Dec of `lastSeasonYear`.

## Diagnostics worth reporting

- **Variance ratio** (`ou.varianceRatio`): simulated index variance over the detrended historical
  one. It is in-sample: the AR parameters and σ_U are fitted on those same seasons (σ_U is set
  so the model matches the observed season variance, or 0 when the AR part already explains it),
  so a ratio near 1 is expected and is **not evidence** that the OU spread is right; only the
  walk-forward backtest is. `varianceRatioWithinBand` (0.8–1.2) is a rough flag, not a test:
  with 10 seasons the historical variance is itself about ±45% uncertain, and the ratio is biased
  up by (n−1)/(n−2) (12.5% at 10 seasons, 3.6% at 30). A ratio below 0.8 suggests OU call and
  put prices are too low.
- **Yearly effect** (`ou.model.yearlyEffect.sigmaUC`): the size of the season-wide random shift; 0
  when the history shows no excess year-to-year variance, or with fewer than 10 usable seasons
  (complete and inside the fit window).
- **Look-ahead and hindcasts:** a `targetSeasonYear` inside the season window is refused
  (look-ahead). A target after the window is out of sample (walk-forward), but the fitted trend is
  still extrapolated as if exact. For long periods (e.g. Oct–Apr) use `lastSeasonYear + 2`, because
  season `last` has not settled at the usual trade date. A target before the window is a hindcast:
  the trend is fitted on later seasons and run backwards.

## Reading a backtest (`run_backtest`)

Each target season is priced using only the seasons before it, then compared with what happened.
Per method:

- **Bias** (`payoffBiasGbp`, `indexBiasHddDegC`): forecast minus realised, averaged; watch the
  bias, not the RMSE, since one season's payoff is a single draw.
- **CRPS** (`meanCrpsHddDegC`, °C·day): how far the whole forecast distribution was from the
  outcome; lower is better.
- **Coverage** (`coverage90` = `insideCount / targetCount`): how often the realised index fell in
  the method's 5–95% range. A method estimated from n past seasons covers less than 90% even when
  it is right: burn about 0.81 over a typical 2001–2024 walk from 1991, detrended burn about 0.77,
  the plug-in normal about 0.87, the detrended normal about 0.84. OU's season-level spread
  includes σ_U, also estimated from n seasons, so OU too can fall short of 90% when it is right.
  With 24 targets a coverage has an sd of about 0.06: 20/24 or fewer happens 21% of the time even
  for a calibrated 90% method.
- **Paired CRPS difference** (`pairedCrpsDiffHddDegC` ± its standard error): the method's CRPS
  minus DETRENDED_NORMAL's, target by target. Negative is better; DETRENDED_NORMAL's own row is
  0 ± 0.
- With about 24 targets (e.g. 2001–2024) the sample is small and consecutive training windows
  share most of their data. The standard errors ignore that overlap, so treat any difference under
  about two standard errors as inconclusive.
