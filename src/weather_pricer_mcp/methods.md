# How the pricer prices an HDD contract, and how to read the results

An HDD (heating degree day) index sums max(0, base − daily mean temperature) over the contract's
accrual days, in °C·day (base 18 °C unless the contract says otherwise). A call pays
tick × max(0, index − strike), a put tick × max(0, strike − index), a swap tick × (index − strike),
optionally capped. All prices below are **expected payoffs**: undiscounted, with no risk loading.
They come from the pricer; never recompute or round them.

## The five methods

- **Burn (BURN):** the average payoff the contract would have had in each historical season of the
  window, taken as it happened. Simple and assumption-free, but it ignores the warming trend and
  only knows as many outcomes as there are seasons. `stdErrorGbp` is the standard error of that
  average.
- **Normal (NORMAL):** a normal distribution fitted to the historical season indices (mean and sd),
  priced in closed form. Smoother than burn; `indexSkewness` shows how far the indices are from
  symmetric.
- **Detrended burn (DETRENDED_BURN):** burn after shifting every past season to the temperature
  level the fitted linear trend predicts for the target season. Only present when a
  `targetSeasonYear` is given. `slopeSignificant` is false when the trend is under about two
  standard errors; then detrending adds noise as much as signal.
- **Detrended normal (DETRENDED_NORMAL):** the normal fitted to the detrended indices. The
  backtest's reference method for paired comparisons.
- **OU (Ornstein–Uhlenbeck daily simulation):** a daily temperature model (seasonal mean with a
  trend, AR(1) anomalies with a monthly volatility, plus a yearly random effect that lets a whole
  season run cold or warm) simulated many times; the price is the average simulated payoff.
  `stdErrorGbp` is Monte Carlo noise only, not model uncertainty. Same seed, same result.

## Diagnostics worth reporting

- **Variance ratio** (`ou.varianceRatio`): simulated over historical (detrended) index variance.
  `varianceRatioWithinBand` (0.8–1.2) is a rough flag, not a test: with 10–30 seasons the
  historical variance is itself uncertain. A low ratio suggests OU option prices are too low.
- **Yearly effect** (`ou.model.yearlyEffect.sigmaUC`): the size of the season-wide random shift; 0
  when the history shows no excess year-to-year variance, or with fewer than 10 seasons.
- **In-sample caution:** with a `targetSeasonYear` inside the season window the pricer refuses
  (look-ahead). A target after the window is a genuine forecast; one before it is a hindcast.

## Reading a backtest (`run_backtest`)

Each target season is priced using only the seasons before it, then compared with what happened.
Per method:

- **Bias** (`payoffBiasGbp`, `indexBiasHddDegC`): forecast minus realised, averaged; watch the
  bias, not the RMSE, since one season's payoff is a single draw.
- **CRPS** (`meanCrpsHddDegC`, °C·day): how far the whole forecast distribution was from the
  outcome; lower is better.
- **Coverage** (`coverage90` = `insideCount / targetCount`): how often the realised index fell in
  the method's 5–95% range. 90% is the target only for OU; methods estimated from n past seasons
  cover less even when correct (about 0.8 for burn over a typical walk).
- **Paired CRPS difference** (`pairedCrpsDiffHddDegC` ± its standard error): the method's CRPS
  minus DETRENDED_NORMAL's, target by target. Negative is better; DETRENDED_NORMAL's own row is
  0 ± 0.
- About 24 targets is a small sample and consecutive training windows overlap, so treat any
  difference under about two standard errors as inconclusive.
