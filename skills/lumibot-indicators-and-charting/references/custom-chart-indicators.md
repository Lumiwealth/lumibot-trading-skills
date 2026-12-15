# Custom chart indicators (saved with the `indicators` tool)

Use this when the person asks you to make, change, or show one of their own
indicators for BotSpot charts ("make me an indicator", "add my own indicator to
the chart", "change my indicator to use 20 bars"). This is not strategy code:
do not create a strategy, a plan, or a backtest for it.

Before saving, make every numeric lookback an editable `InputSpec`, even when
the request supplies its default (for example “10 trading days”). Read that
setting in both initialization and calculation; a reusable indicator must still
work when the person changes it. A correct default with a fixed internal
window is incomplete.

An indicator has two different keys: Python's `Indicator.key` identifies its
calculation class; the save result's `chartKey` identifies the private saved
object. For chart placement, copy the returned `chartKey` verbatim. Do not use
the Python key, output name, title abbreviation or a reconstructed UUID. An exact
saved name is only an alternative when the chart tool explicitly supports it.
Read the chart state after placement and verify the requested indicator and
version are present before claiming completion. If the ordinary tool reports a
missing indicator, correct the reference from the actual save result.

## Save it with the `indicators` tool

- `action: "create"` with `name`, a short `description`, the full Python
  `source`, and `metadata` (`placement`: `"overlay"` draws on the price,
  `"pane"` draws in its own pane; `outputs`: `[{ "name": "<output id>" }]`).
- If a save is refused, the reply names each problem in the code. Fix exactly
  those and save again; only say it is saved after a save succeeds.
- `action: "update"` with the indicator id and the full new `source` saves a new
  version; old versions are kept, so anything pinned to one keeps working.
  Without `source` only the name or description changes.
- `action: "list"` and `action: "get"` read what the person already has. Check
  `list` before creating a near-duplicate.
- Indicators are private to their owner. Never ask for or show another
  person's indicator code.

After saving and before you reply, check `live_chart` `action: "list"`. When the
person has a chart open, add the indicator to that chart yourself with
`action: "add_indicator"` and the `chartKey` the save returned, even when they only
asked you to create it, and do not open another chart. If no chart exists and
the request names an instrument to show it on, load `chart-artifacts`, choose
the available source and create that chart with the saved `chartKey`. Read back
the placement before replying; do not replace this requested work with manual
button instructions. If neither an open chart nor a requested instrument is
available, report the successful private save and ask which instrument to use.
Live updates start when they turn on **Live** on that chart.

The reply says in plain words what it shows, names every choice you made for the
person (kind of average, lengths, which price, session hours) and one honest
limit (for example: averages lag, a level is not a forecast).

## Converting an indicator from another platform

Use this same private chat workflow for supplied indicator source. Preserve the
source language's version, arithmetic, state, editable input names and labels,
and plotted output kinds. Do not replace conversion with a new page, manual
Save instructions, a strategy, or a backtest. Keep supplied and translated code
in the person's private indicator; it does not belong in a public built-in,
example or skill.

For Pine Script, preserve `na` rather than inventing zero to avoid a division
error. An undefined ratio remains `None`. `ta.ema` starts with the first defined
source; later undefined sources leave its previous state and output unchanged.
Continue emitting that last EMA value on such a bar. `ta.sma` averages the latest
length defined observations, rather than counting undefined observations as
zero or as part of the required length. Keep leading outputs undefined until
their actual prerequisites exist. Check the beginning of history and gaps as
well as the latest converged values. An explicit `nz` or conditional replacement
in the source is different: preserve that replacement where it appears.

A color input must affect the rendered output. The existing Indicator contract
supports a class-method `describe(cls, inputs=None)` override; it is not limited
to the colors in the class-level `OutputSpec` declarations. Resolve inputs,
copy the normal description, and update the corresponding output's color:

```python
@classmethod
def describe(cls, inputs=None):
    resolved = cls.resolve_inputs(inputs or {})
    description = super().describe(inputs)
    for output in description["outputs"]:
        if output["id"] == "average":
            output["color"] = resolved["line_color"]
    return description
```

This example assumes the class declares the `average` output and `line_color`
input. Keep the source's exact defaults and connect its actual input/output
identifiers. Do not remove useful color inputs or leave them inert. A change
to an input recomputes the description through this same supported contract.

Pine semantics: [operators](https://www.tradingview.com/pine-script-docs/v5/language/operators/),
[undefined ratios and averages](https://www.tradingview.com/pine-script-docs/v5/writing/debugging/),
and [function reference](https://www.tradingview.com/pine-script-reference/v5/).

## Write a LumiBot `Indicator` class

To trade from a saved indicator, see "Saved custom indicators in a strategy" in
`computing-indicators.md`. Keep it one class in one file; it runs in a locked process with no files and no keys, but it
may call public web APIs over HTTP(S).

```python
from collections import deque

from lumibot.indicators import Indicator, InputSpec, OutputSpec


class RangeMidline(Indicator):
    key = "range_mid"          # lowercase, unique within the file
    version = 1                # bump when the math changes
    title = "Range midline"
    short_title = "RMID"
    overlay = True             # True: on the price chart; False: own pane

    inputs = [InputSpec("length", "int", 10, min=1, label="Length")]
    outputs = [OutputSpec("mid", "Midline", "line", "#F59E0B")]

    def init_state(self):
        n = self.inputs["length"]
        return {"highs": deque(maxlen=n), "lows": deque(maxlen=n)}

    def step(self, state, bar):
        state["highs"].append(bar.high)
        state["lows"].append(bar.low)
        if len(state["highs"]) < self.inputs["length"]:
            return {"mid": None}   # not enough bars yet
        return {"mid": (max(state["highs"]) + min(state["lows"])) / 2}
```

Rules that matter:

- `step(state, bar)` gets one bar at a time (`bar.open`, `bar.high`, `bar.low`,
  `bar.close`, `bar.volume`, `bar.time`, plus `bar.hl2`, `bar.hlc3`,
  `bar.ohlc4`) and returns one value per declared output. Return `None` until
  there is enough data; never invent a value.
- Every number the person might tune (a lookback such as "the last 14 bars",
  a smoothing length, a multiplier) is an `InputSpec` with that default, read
  from `self.inputs`; never hard-code it in `init_state` or `step`. Guide-line
  values go in `levels`. A rate of change over N bars needs N + 1 closes;
  derive the window size from the input (`self.inputs["length"] + 1`), not a
  second hard-coded default. Changing the input must change the calculation.
- Keep running state in `init_state`, not in globals, so live updates continue
  from history instead of recomputing everything.
- Output kinds: `"line"`, `"step"`, `"area"`, `"histogram"`, `"columns"`,
  `"circles"`, `"cross"`, `"scatter"`, `"shape"` (a marker with optional text),
  `"fill"` (shades between two outputs), `"background"` (colors the bar's column),
  `"bar_color"` and `"candle"`. Style options (`line_width`, `line_style`, `palette`
  + `color_by`, `shape`, `location`, `text`, `between`, `display`) are listed in
  the Pine Script and MQL5 conversion skill's
  `references/convert-to-botspot.md`. A request such as "show a
  green background when it is bullish" is a `"background"` output on this chart, not
  a separate chart. `step` returns only numbers: a `"background"`, `"bar_color"`
  or `"shape"` output is `1` (or a palette index) on the bars to draw and `None`
  elsewhere, and its color lives in the `OutputSpec`, for example
  `OutputSpec("lined_up", "Lined up", "background", "#22C55E33")` with
  `"lined_up": 1 if fast > mid > slow else None`. A color string from `step`
  breaks the chart. Fixed guide lines (for example 70/30) go in `levels` as
  `Level(70, "High")` objects (see below).
- Use the indicator math LumiBot already has (its built-ins follow
  TradingView's formulas) rather than TA-Lib where they differ.
- Imports: the standard library, `numpy`, `pandas`, `requests` and
  `lumibot.indicators`. No `eval`, `exec`, `open`, or dunder tricks; the save
  check refuses them.

### Own pane with guide lines

An oscillator (0 to 100, a ratio, a score) goes in its own pane: `overlay = False`
and metadata `placement: "pane"`. Guide lines are `Level` objects.

```python
from collections import deque

from lumibot.indicators import Indicator, InputSpec, Level, OutputSpec


class CloseInRange(Indicator):
    key = "close_in_range"
    version = 1
    title = "Close in range"
    short_title = "CIR"
    overlay = False            # own pane under the price

    inputs = [InputSpec("length", "int", 14, min=2, label="Length")]
    outputs = [OutputSpec("score", "Score", "line", "#3B82F6")]
    levels = [Level(80, "High"), Level(20, "Low")]   # guide lines: Level objects

    def init_state(self):
        n = self.inputs["length"]
        return {"highs": deque(maxlen=n), "lows": deque(maxlen=n)}

    def step(self, state, bar):
        state["highs"].append(bar.high)
        state["lows"].append(bar.low)
        if len(state["highs"]) < self.inputs["length"]:
            return {"score": None}
        top, bottom = max(state["highs"]), min(state["lows"])
        if top == bottom:
            return {"score": 50.0}
        return {"score": 100.0 * (bar.close - bottom) / (top - bottom)}
```

**Declarations are objects, never dicts.** `inputs` holds `InputSpec(...)`,
`outputs` holds `OutputSpec(...)` and `levels` holds `Level(value, label)`, all
imported from `lumibot.indicators`. A dict such as `{"value": 70, "label": "70"}`
looks harmless but the indicator cannot load: it breaks the chart it is added to.
The ids `step` returns must be exactly the ids in `outputs`.

**Every save is test-run.** Before saving, BotSpot loads the code in the chart
sandbox, describes it and runs it over sample bars. If the save is refused, the
reply lists each problem (for example "levels[0] must be a Level(...) object, got
dict"). Fix those exact problems and save again; do not tell the person it is
saved until a save succeeds.

### What goes on the price chart, and lines that switch sides

- With `overlay = True`, every output is drawn on the price scale. Only output
  prices there (a level, a band, a stop). Never output a direction (-1/+1), a
  state, a signal flag or a count from an overlay indicator: it squashes the
  price axis to a range that includes 0. Keep it in `state`, or, when the
  person wants to see it, make it a separate `overlay = False` indicator.
- A line that switches between two bands (SuperTrend, Chandelier exit, a
  trailing stop) is two outputs, one per side (for example `"long_stop"` and
  `"short_stop"`). Each is `None` on bars where the other side is active, so
  the chart draws separate segments instead of one line jumping between bands.

```python
    outputs = [
        OutputSpec("up", "Up trend", "line", "#22C55E"),
        OutputSpec("down", "Down trend", "line", "#EF4444"),
    ]

    def step(self, state, bar):
        ...  # compute `line` and `trend` (1 up, -1 down) from the inputs
        if trend == 1:
            return {"up": line, "down": None}
        return {"up": None, "down": line}
```

- Preserve the smoothing operator when translating Pine built-ins. `ta.atr(n)`
  is Wilder's RMA of true range, not a rolling SMA. Seed it with the first
  n true ranges' arithmetic mean; afterwards update with
  `atr = (previous_atr * (n - 1) + true_range) / n`. Keep this recurrence even
  when that ATR feeds another indicator's bands or stops. A deque average on
  every bar silently changes the supplied formula.
- SuperTrend follows TradingView exactly. With `atr` = Wilder's ATR (RMA of
  true range), `basic_upper = hl2 + factor * atr`,
  `basic_lower = hl2 - factor * atr`:
  `upper = basic_upper if basic_upper < prev_upper or prev_close > prev_upper else prev_upper`;
  `lower = basic_lower if basic_lower > prev_lower or prev_close < prev_lower else prev_lower`.
  The direction flips using the current bar's finalized bands: when the
  previous line was the upper band, it turns up when `close > upper`;
  when it was the lower band, it turns down when `close < lower`. The first
  bar with an ATR starts in a downtrend on the upper band (Pine's default).
  The line is `lower` in an uptrend and `upper` in a downtrend.
  Preserve that initial band as well as later flips. In the example's
  convention (`1` up, `-1` down), initialize the first ATR state to `-1`
  and emit the upper/down line. Pine's own reversed signs instead start at
  `1` down. Starting at `1` while defining positive as up is incorrect; later
  convergence does not repair the earlier plotted values.
- Warm-up: a value built from other values (Hull's chained weighted averages,
  an ATR feeding a band) is `None` until every part exists. Check each part
  for `None` before doing math with it; a crash on the first bars breaks the
  chart it is added to. For a moving average of another indicator’s output,
  check the entire window for `None` before `sum(window)` or weighted math;
  having enough rows does not mean those rows have warmed up.

### Daily values on an intraday chart

A value from a higher timeframe of the same symbol (yesterday's high and low, a
daily EMA on hourly bars, Pine `request.security(syminfo.tickerid, "D", ...)`) is
built from the chart's own bars: group them by New York date in `state` and show
only finished days, so nothing peeks at today's close.

```python
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

    def init_state(self):
        return {"day": None, "high": None, "low": None, "close": None, "shown": {}}

    def step(self, state, bar):
        day = bar.time.tz_convert(NEW_YORK).date()
        if day != state["day"]:
            if state["day"] is not None:      # the day that just finished
                state["shown"] = {"prior_high": state["high"], "prior_low": state["low"]}
                # a daily EMA or SMA updates here, once, from state["close"]
            state.update(day=day, high=bar.high, low=bar.low)
        else:
            state["high"], state["low"] = max(state["high"], bar.high), min(state["low"], bar.low)
        state["close"] = bar.close
        return dict(state["shown"])           # held for the whole next day
```

On a daily chart "yesterday" is simply the previous bar. Say in the reply which
session the days follow.

### Changing an indicator that is already on a chart

`indicators` `action: "update"` saves version N, but the chart stays on the
version it was added with. Move it with `live_chart` `action:
"update_indicator"` (its `instanceId` and `version: N`), then read the result
with `live_chart` `action: "summarize"` before saying the lines are right.

### Public data in an indicator

An indicator may fetch public data with `requests` (keyless public endpoints
only), for example the 10-year Treasury yield from FRED's public CSV:
`https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10`. Fetch once (keep
it in `state`, sorted by date), and for each bar return the latest
observation dated on or before the bar's date (weekends and holidays have no
row of their own, so an exact-date lookup leaves gaps). Return `None` only
before the first observation; skip missing values such as `.`. When the person wants outside data on their live chart,
save it as an indicator like this; do not switch to `run_data_analysis` or
say the live chart cannot show it.

More examples and the full reference: LumiBot docs, "Indicators" section
(`lookup_lumibot_docs` with "custom indicator").
