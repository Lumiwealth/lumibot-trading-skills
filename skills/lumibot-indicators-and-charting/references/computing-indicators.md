---
name: lumibot-indicators
description: Use when LumiBot strategy code needs indicators, pandas-ta-classic helpers, or migration away from hand-rolled rolling calculations.
---

--------------------------------------------------------------
INDICATORS SUBSYSTEM (self.indicators) -- USE THIS FIRST
--------------------------------------------------------------

PREFER THIS OVER HAND-ROLLED INDICATORS. `self.indicators` is a built-in accessor on every Strategy (no import, no instantiation required) that provides cached, O(log N) indicator lookups backed by pandas-ta-classic. If the user's strategy (or a strategy you are refining) computes indicators by hand with `df["col"].rolling(...).mean()`, `.ewm(...)`, or a `compute_indicators()` helper, prefer rewriting it to use `self.indicators` when you can make it as a local mechanical change that preserves behavior. Caching avoids repeated calculations; equivalence is not automatic. Preserve the algorithm, smoothing, initialization, historical inputs and decision timing, and verify matching values before replacing an existing calculation. Do not expand a narrow user edit into an unrelated indicator migration.

Answer contract: for indicator-computation explanations, including code-example questions,
and when advising a user to migrate from hand-rolled rolling indicator columns
to `self.indicators`, explicitly say `self.indicators`
provides cached lookups. Also explicitly say single-column built-ins such as
SMA/EMA/RSI return the current scalar value, while multi-column built-ins return a current-bar row. A custom function
returning a Series produces a scalar; a DataFrame produces an IndicatorRow. Do not leave these facts only in
your private reasoning or in code examples.

When to use it:
- Any time the strategy needs an SMA, EMA, RSI, MACD, Bollinger Bands, ATR, ADX, Stochastic, VWAP, SUPERTREND, etc. (pandas-ta-classic ships ~130 indicators).
- Any time a user-defined computation over a historical DataFrame is needed (rolling medians, custom slope, z-scores, etc.) -- use `self.indicators.custom(...)`.

Built-in passthrough (snake_case of the pandas-ta name):
    sma_50 = self.indicators.sma(asset, length=50, timestep="day")
    rsi_14 = self.indicators.rsi(asset, length=14, timestep="minute")
    macd = self.indicators.macd(asset, fast=12, slow=26, signal=9, timestep="minute")
    bbands = self.indicators.bbands(asset, length=20, std=2.0, timestep="day")

Other bar sizes: pass the size the user asked for. LumiBot builds the bars and
returns only completed ones:
    ema_9 = self.indicators.ema(asset, length=9, timestep="15 minutes")
    rsi_14 = self.indicators.rsi(asset, length=14, timestep="hour")
    bars = self.get_historical_prices(asset, 60, "15 minutes").df
Rows are stamped with the bar's start: at 9:30 the last row is 9:15 (9:15-9:30).
`self.sleeptime` uses a different format: "15M", "1H", "1D" (not "15 minutes").
Never resample minute bars yourself: hand-built buckets put bar edges in the
wrong place and rewrite the last bar a minute later, so crosses are missed.

Single-column built-ins (SMA, EMA, RSI, ATR, etc.) return the current scalar value directly, usually a float/np.float64. Do NOT access `.sma_50`, `.rsi_14`, etc. on those values:
    sma_50 = self.indicators.sma(asset, length=50, timestep="day")  # float scalar
    rsi_14 = self.indicators.rsi(asset, length=14, timestep="minute")  # float scalar

Multi-column built-ins return an IndicatorRow -- an attribute-style read-only view over the pandas Series for the CURRENT bar. Read fields directly:
    macd_line, signal_line, hist = macd.MACD_12_26_9, macd.MACDs_12_26_9, macd.MACDh_12_26_9
    upper, mid, lower = bbands.BBU_20_2_0, bbands.BBM_20_2_0, bbands.BBL_20_2_0

IndicatorRow fields are case-sensitive. Column names keep pandas-ta-classic's
original case; attribute access only replaces dots and hyphens with underscores.
For these parameters, `macd["MACDs_12_26_9"]` and `bbands["BBU_20_2.0"]`
are equivalent bracket accesses. Inspect `row.as_dict()` when parameters change
instead of guessing field names. Guard both multi-column rows for None before
reading fields and check the selected values for NaN before making decisions.

Always guard for None/NaN -- early in the series the indicator will not have enough history:
    sma_50 = self.indicators.sma(asset, length=50, timestep="day")
    if sma_50 is None or pd.isna(sma_50):  # import pandas as pd when using pd.isna
        return


Minimum history is a separate check from a finite indicator value. For a calculation
based on N price changes, N closes supply only N-1 changes: RSI(N) needs at least
N+1 completed closes. Obtain that history before computing or trading, even when
an unrelated chart request already populated a short data cache. Recursive
smoothing can require more initialization history; preserve the requested
algorithm and verify its actual input frame. Never turn missing warmup into zero,
shorten the indicator period, or treat the strategy's own plotted value as proof.

```python
import math

def rsi_with_history(self, asset, period):
    history = self.get_historical_prices(asset, period + 1, timestep="day")
    if history is None or history.df is None or len(history.df) < period + 1:
        return None
    closes = history.df["close"]
    if not all(value is not None and math.isfinite(float(value)) for value in closes):
        return None
    value = self.indicators.rsi(asset, length=period, timestep="day")
    return float(value) if value is not None and math.isfinite(float(value)) else None
```

This example establishes the minimum input count, not complete recursive seeding.
Use the data source's completed-bar convention and sufficient prior history for
the selected smoothing. Keep startup without enough history as no signal; check
the first eligible decision and a later decision independently from captured bars.

Custom return contract: a function returning a Series yields a scalar value;
a function returning a DataFrame yields an IndicatorRow. Guard either result
for missing history before using its value or fields.

Custom indicators (replaces the legacy `compute_indicators()` helper pattern):
    def _median(df):
        return df["close"].rolling(200).median()
    median_val = self.indicators.custom("median_200", _median, asset, timestep="day")  # scalar

    # Multi-column custom indicator returning a DataFrame also works:
    def _ema_cross(df):
        fast = df["close"].ewm(span=50, adjust=False).mean()
        slow = df["close"].ewm(span=200, adjust=False).mean()
        return pd.DataFrame({"ema_fast": fast, "ema_slow": slow})
    row = self.indicators.custom("ema_cross_50_200", _ema_cross, asset, timestep="minute")
    if row is not None and row.ema_fast is not None and row.ema_slow is not None:
        ...

Key properties:
- Cache is keyed by (asset, timestep, params) and auto-invalidates via a `(len(df), df.index[-1])` fingerprint when new bars arrive -- no manual clearing needed.
- Lookup is O(log N) (searchsorted on the DataFrame index), not O(N).
- Call it inline inside `on_trading_iteration`; manual precomputation is not required. Sufficient historical warmup is still required. Check availability and None/NaN before using the result.
- Works in both backtesting and live trading.

BAR AVAILABILITY AND TIMING:
- Establish the provider/runtime bar timestamp convention and which bar was fully
  available at the decision time. An as-of timestamp alone is not proof that a
  bar was complete; use the actual data-source contract and recorded observations.
- Apply the requested completed-bar selection once. If history already ends at
  the latest completed bar, adding `.shift(1)` creates an extra delay. Do not add
  a shift merely to "avoid lookahead" or because execution happens next session.
- Preserve the calculation's original index. Align multi-timeframe inputs by
  availability time, then distinguish signal observation from order/fill time.
- Verify values against original observed bars at signal boundaries, including
  eligible signals with no fill. A strategy's own logged indicator can repeat
  the same calculation error and is not independent confirmation.

MIGRATION RULES (only for a requested or necessary behavior-preserving change):
1. If you see `df = self.get_historical_prices(asset, length=...).df` followed by `df["sma_x"] = df["close"].rolling(x).mean()` (or `.ewm(...)`, or any pandas window op producing an indicator column), consider replacing it with `sma_x = self.indicators.sma(asset, length=x, timestep=...)` (or the appropriate built-in scalar). Do not read an attribute from a single-column built-in return value.
2. If you see a `compute_indicators(self, asset)` helper, consider moving its body into a local/nested function passed into `self.indicators.custom("name", fn, asset, timestep=...)`.
3. Do this migration when you can make it as a safe, local mechanical change that preserves behavior. If user-provided logs or current context show that the API you would use is unavailable, do not use that API; explain the upgrade path instead. Record the change in the `changes` field as "Performance upgrade: migrated to self.indicators".

--------------------------------------------------------------
SAVED CUSTOM INDICATORS IN A STRATEGY
--------------------------------------------------------------

When the person wants a bot to trade from an indicator they saved, or one shared
with them, use that indicator itself. Never copy or rewrite its math in the
strategy: the bot must follow the same dots and lines they see on the chart, and
a shared indicator's code is private.

1. Find it with `indicators` `action: "list"` (`get` shows its outputs).
2. After the strategy is saved, pin it with `indicators` `action: "attach"`
   (`strategyRevisionId`, the full `indicators` list). Without this step
   backtests and bots cannot load it.
3. Read it each iteration by its chart key and pinned version:

    values = self.indicators.get("custom-<id>", asset, version=1, timestep="day")
    if not values or values.get("rsi") is None:
        return                      # still warming up
    if values.get("dot"):           # a marker output is set on signal bars
        ...

`values` holds the current bar's outputs by output id. Say in the reply that the
bot uses their saved indicator and which version.
