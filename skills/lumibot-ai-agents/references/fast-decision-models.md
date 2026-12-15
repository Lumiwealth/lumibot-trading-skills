# Fast Single-Pass Decision Models (`self.agents.decide()`)

Load this reference whenever building or editing a fast-decision strategy or a two-tier hybrid decision-gate + agent team across ANY asset class (stocks, ETFs, options, futures, crypto, perpetuals, Kalshi prediction markets, multimodal charts, or news catalysts).

## 1. Choose the Right AI Architecture (3 Distinct Shapes & 2-Layer Gate)

| Shape | How It Works | Agent Count | Best For |
| --- | --- | --- | --- |
| **Regular Multi-Turn LLM Agent Team** | `self.agents.create()` + `.run()` tool-calling loops (web, news, SEC, FRED, memory). Sole terminal trader (`allow_trading=True`) places orders. | 2+ agents (`researcher` + `trader`) | Open-ended research, portfolio rotation, macro/SEC/media investing on daily/weekly/event cadence. |
| **2-Layer Fast Decision Gate (Python + `decide()`)** | **Layer 1:** Deterministic Python pre-filters setups, ranges, cooldowns, and position limits (**0 `decide()` calls on quiet bars**). **Layer 2:** Standalone `self.agents.decide()` evaluates compact structured or multimodal evidence against typed `choice`, `predicate`, and `score` questions in one forward pass (**zero output tokens, zero tool calls**), then Python executes deterministic sizing, stops, and bracket orders. | **0** `self.agents.create()` agents | Intraday breakouts/scalpers, stock/ETF momentum confirmation, options credit-spread approval gates, Kalshi prediction-market edge & event shocks, crypto perp squeezes, dynamic exit management, earnings/macro event vetoes, multimodal chart vision gates, conviction-score sizing. |
| **Two-Tier Hybrid (Fast Gate + Agent Team)** | **Layer 1:** Fast `self.agents.decide()` gate screens every check. Quiet `hold` bars exit immediately (**0 multi-turn agent runs**). **Layer 2:** Only rare high-conviction regime shifts wake the `researcher` (`allow_trading=False`, `replay_scope="research"`) + `trader` (`allow_trading=True`, `allow_network=False`) team. | 2+ agents gated by `self.agents.decide()` | Multi-asset daily/intraday portfolios that want cheap screening on every bar and deep tool-using research only on regime shifts. |

## 2. Model Selection & Dual-Provider Parity (CRITICAL)

- **BotSpot Decisions API models (ALWAYS available for `self.agents.decide()`):**
  - **Google (`google/gemini-decision-1`)**: dedicated sub-second decision model (`~465 ms`, `$0.10/1M` input, `$0.00` output, preferred default on BotSpot).
  - **OpenAI (exact OpenAI model id from `CURRENT AI MODELS`, e.g., the Fast/Smart/default OpenAI model)**: OpenAI `/v1/decisions` model (use alongside `google/gemini-decision-1` when the customer asks for OpenAI or dual-provider consensus).
- **CRITICAL CATALOG RULE (NEVER STALL OR DOWNGRADE):** `account:models` reports chat-picker models and may omit `google/gemini-decision-1` or omit a `supportsDecisions` field. That does **NOT** mean `self.agents.decide()` is unavailable! **NEVER** stall asking permission, refuse `self.agents.decide()`, or downgrade a fast-decision request (including Kalshi or crypto perpetuals) into a slow 2-agent `researcher` + `trader` loop just because `account:models` lacks `google/gemini-decision-1` or a `decisions` flag. Likewise, **NEVER** stall asking permission when an optional secondary feed (such as perpetual historical funding rates or news headlines) is unavailable in backtests: build and save the standalone `self.agents.decide()` bot immediately, pass `"unavailable"` in `evidence["json"]` when that feed is absent, and note that limitation honestly in your final reply.
- **Cross-provider wire parity (LumiBot `>= 4.6.121` & BotSpot Decisions gateway):** Write ONE portable question and evidence schema:
  - `score` questions written with `"levels": [{"label": ..., "description": ...}, ...]` automatically map to OpenAI `levels` AND Google Gemini's ordered `criteria` list (`"type": "score"`).
  - Multimodal image evidence passed via `{"type": "input_image", "image_url": "data:image/png;base64,..."}` (or `evidence={"text": ..., "json": ..., "image": chart_uri_or_png_bytes}`) automatically maps to OpenAI `input_image` AND Google Gemini `"type": "image"` (`data` + `mime_type`).
- **NEVER** pass Claude (`anthropic/*`), Grok (`xai/*`), or Gemini 4 (`gemini-4-*`) into `self.agents.decide()` because they do not expose a Decisions API endpoint.

## 3. Exact `self.agents.decide()` API, Refusal Guard & Hard Pitfalls

```python
decision = self.agents.decide(
    model="google/gemini-decision-1",  # or any `decisions`-tagged model id from CURRENT AI MODELS
    evidence={
        "text": "Short task instruction describing the setup.",
        "json": {"symbol": "SPY", "last_price": 506.0, "ema_9": 503.4, "ema_21": 501.1},
    },
    questions=[
        {
            "type": "choice",
            "name": "action",
            "instructions": "Select buy to confirm entry or hold to skip.",
            "choices": [
                {"value": "buy", "description": "Confirm entry."},
                {"value": "hold", "description": "Skip setup."},
            ],
        },
        {
            "type": "predicate",
            "name": "trend_confirmed",
            "instructions": "Is the breakout trend cleanly confirmed?",
        },
        {
            "type": "score",
            "name": "conviction",
            "instructions": "Rate conviction from 0 (none) to 3 (very strong).",
            "levels": [
                {"label": "none", "description": "No edge."},
                {"label": "moderate", "description": "Moderate edge."},
                {"label": "strong", "description": "Strong edge."},
                {"label": "very_strong", "description": "Very strong edge."},
            ],
        },
    ],
)
# Always guard OpenAI/provider `type="refusal"` answers so one refused sub-question never crashes the bot:
if decision.has_refusal or any(getattr(a, "refused", False) for a in decision.answers.values()):
    return
action = decision.choice("action", default="hold")                     # str ("buy" or "hold")
prob = float(decision.probability("trend_confirmed", default=0.0))     # float in [0.0, 1.0]
score = float(decision.score("conviction", default=0.0))               # float in [0.0, len(levels) - 1]
```

**Hard API Rules (Breaking These Causes Guaranteed Crashes or 0 Trades):**
1. **Valid keyword arguments ONLY:** `model`, `evidence`, `questions`, and optional `timeout_seconds`, `cache`, `replay_scope`, `prompt_cache_key`. **NEVER** pass `reasoning_effort=`, `system_prompt=`, `task_prompt=`, or `tools=` to `self.agents.decide()` (raises `TypeError`).
2. **`DecisionResult` is an object, NOT a dict:** NEVER write `isinstance(decision, dict)` (always `False`, silently drops every trade). NEVER write `decision.action` or `getattr(decision, "action")` (raises `AttributeError` / returns `None`). Always use `decision.choice("name", default=...)`, `decision.probability("name", default=...)`, `decision.score("name", default=...)`, or `getattr(decision.get("name"), "choice", "hold")`.
3. **OpenAI `type="refusal"` guard (PRODUCTION-CRITICAL):** OpenAI `/v1/decisions` can return `type="refusal"` on any individual sub-question (`ans.refused == True`, `probability`/`choice`/`score` is `None`), which raises `ValueError` if `.choice()`/`.probability()`/`.score()` is called without a guard or `default=`. ALWAYS check `if decision.has_refusal:` (or `if ans.refused:` across `decision.answers.values()`) AND pass safe `default=` fallbacks (`default="hold"`, `default=0.0`) so one refused sub-question fails closed cleanly instead of crashing the bot.
4. **Standalone means 0 created agents:** When Python owns execution, do NOT call `self.agents.create(...)` (not even a dummy agent to attach `rules_path`). Only call `self.agents.create(...)` in a two-tier hybrid that actually invokes `.run(...)` on the created researcher and trader.
5. **`replay_scope` rule:** On `self.agents.create(..., replay_scope=...)`, ONLY `"full"` or `"research"` are valid values (any custom string raises `ValueError`). On `self.agents.decide(..., replay_scope=...)`, arbitrary string keys are accepted.
6. **Unavailable optional feeds & no hand-rolled exchange HTTP:** NEVER call raw `requests.get(...)` or `urllib` to external exchange REST endpoints (such as Binance `fapi/v1/fundingRate`) inside `on_trading_iteration()`. Read `getattr(self.broker.data_source, "funding_rates", None)` if present; whenever optional funding rates or news headlines are absent, pass `"unavailable"` inside `evidence["json"]` and STILL run `self.agents.decide()` on qualifying price/volatility setups rather than `if funding is None: continue`.
7. **Question types & scales:** ALWAYS use `type="predicate"` for any calibrated `[0.0, 1.0]` probability estimate (such as true YES probability, squeeze confirmation, or trend confirmation; never approximate a probability with a 0..100 `score` ladder). Use `type="score"` with 4 ordered levels (`0..3`) for conviction, clarity, or sizing tiers (for example `min_clarity_score = 2.0`), and `type="choice"` for discrete trade actions.
8. **Fail closed:** On any refusal, missing answer, or sub-threshold probability, take zero trade action and do not wake downstream agents.

## 4. Fast-Backtesting & Rate-Limit Discipline (Zero Wasted Calls on Quiet Bars)

- **ALWAYS pre-filter in Python BEFORE calling `self.agents.decide()`:** compute EMAs, 20-bar breakout highs/lows, ORB ranges, odds jumps, option chain candidates, or cooldowns (`self.vars.bar_index - self.vars.last_decide_bar >= cooldown_bars`) deterministically in Python first.
- Quiet sideways bars MUST execute **0 `self.agents.decide()` calls** so multi-week intraday backtests run in seconds.
- Always track bar counters, evaluated tickers, and cooldowns in `self.vars` using JSON-safe primitives.
- **Kalshi Prediction-Market Rate-Limit Safety (`Asset.AssetType.PREDICTION_CONTRACT`):**
  - Focus on ONE liquid series (for example `KXFED` or `KXCPI`, `limit=4`) on a bounded cadence (`self.set_market("24/7")`, `self.sleeptime = "1H"` for intraday event monitors or `"1D"` / multi-day for slower macro series). **NEVER** scan 8+ series x YES/NO + hourly historical bars every day (hits Kalshi rate limits and stalls backtests).
  - Fetch ONLY a single `"yes"` quote per contract (`yes_asset = Asset(ticker, asset_type=Asset.AssetType.PREDICTION_CONTRACT, outcome="yes")`, `quote = self.get_quote(yes_asset)`) and derive the NO implied ask directly from the same quote (`implied_yes = float(quote.ask)`, `implied_no = round(1.0 - float(quote.bid), 4)`) rather than double-fetching separate YES and NO quotes.
  - Buying NO on Kalshi is `Order.OrderSide.BUY` on `Asset(ticker, asset_type=Asset.AssetType.PREDICTION_CONTRACT, outcome="no")`, never a short YES order.

## 5. Chart Visibility (Always Pass `Asset` Objects)

- Every fast-decision strategy should plot its key decision levels/indicators (`self.add_line(...)`) and entry/exit/veto markers (`self.add_marker(...)`) so users see why trades fired directly on the strategy chart.
- **CRITICAL TYPE RULE:** Pass a LumiBot `Asset(...)` instance to `asset=`, **NEVER a raw string** like `asset="SPY"` (raises `TypeError: Invalid asset parameter in add_line() method`):
  ```python
  asset = Asset(symbol, asset_type=Asset.AssetType.STOCK)
  self.add_line(f"{symbol} EMA 9", ema_fast, color="#22c55e", asset=asset)
  self.add_marker(f"{symbol} Buy", last_price, color="#22c55e", symbol="arrow-up", detail_text="AI buy", asset=asset)
  ```

## 6. Minimal Copy-Pasteable Templates

### Template A: Stock/ETF Intraday Breakout + Chart Markers + Bracket + Cooldown
```python
from lumibot.entities import Asset, Order
from lumibot.strategies import Strategy


class FastDecisionEtfBreakout(Strategy):
    parameters = {
        "symbols": ["SPY", "QQQ"], "fast_ema": 9, "slow_ema": 21, "breakout_bars": 20,
        "cooldown_bars": 4, "allocation": 0.25, "stop_pct": 0.01, "target_pct": 0.02,
        "decision_model": "google/gemini-decision-1",
    }

    def initialize(self):
        self.set_market("NYSE")
        self.sleeptime = "5M"
        self.vars.bar_index = 0
        self.vars.last_decide_bar = {}

    def on_trading_iteration(self):
        self.vars.bar_index = int(self.vars.get("bar_index", 0)) + 1
        last_map = dict(self.vars.get("last_decide_bar", {}))
        lookback = int(self.parameters["breakout_bars"])
        for symbol in self.parameters["symbols"]:
            asset = Asset(symbol, asset_type=Asset.AssetType.STOCK)
            bars = self.get_historical_prices(asset, max(lookback, 21) + 5, "minute")
            if bars is None or bars.df is None or len(bars.df) < max(lookback, 21) + 2:
                continue
            closes = bars.df["close"].dropna()
            ema_fast = float(closes.ewm(span=int(self.parameters["fast_ema"]), adjust=False).mean().iloc[-1])
            ema_slow = float(closes.ewm(span=int(self.parameters["slow_ema"]), adjust=False).mean().iloc[-1])
            last_px = float(closes.iloc[-1])
            prior_high = float(closes.iloc[-(lookback + 1):-1].max())
            self.add_line(f"{symbol} EMA 9", ema_fast, color="#22c55e", asset=asset)
            self.add_line(f"{symbol} EMA 21", ema_slow, color="#f59e0b", asset=asset)

            pos = self.get_position(asset)
            if (pos and float(pos.quantity) > 0) or ema_fast <= ema_slow or last_px <= prior_high:
                continue
            if (self.vars.bar_index - int(last_map.get(symbol, -999))) < int(self.parameters["cooldown_bars"]):
                continue

            last_map[symbol] = self.vars.bar_index
            self.vars.last_decide_bar = last_map
            decision = self.agents.decide(
                model=self.parameters["decision_model"],
                evidence={"text": f"Confirm intraday breakout for {symbol}.",
                          "json": {"symbol": symbol, "price": round(last_px, 2), "ema9": round(ema_fast, 2), "ema21": round(ema_slow, 2), "prior_high": round(prior_high, 2)}},
                questions=[{"type": "choice", "name": "action", "instructions": "Select buy to confirm or hold to skip.",
                            "choices": [{"value": "buy", "description": "Confirm breakout."}, {"value": "hold", "description": "Skip setup."}]}],
            )
            if decision.choice("action") != "buy":
                self.add_marker(f"{symbol} Veto", last_px, color="#ef4444", symbol="circle", detail_text="AI hold", asset=asset)
                continue
            qty = int((float(self.cash) * float(self.parameters["allocation"])) // last_px)
            if qty <= 0:
                continue
            order = self.create_order(
                asset, qty, Order.OrderSide.BUY, order_class=Order.OrderClass.BRACKET,
                secondary_stop_price=round(last_px * (1.0 - float(self.parameters["stop_pct"])), 2),
                secondary_limit_price=round(last_px * (1.0 + float(self.parameters["target_pct"])), 2),
            )
            self.submit_order(order)
            self.add_marker(f"{symbol} Buy", last_px, color="#22c55e", symbol="arrow-up", detail_text="AI confirmed", asset=asset)
```

### Template B: Options Put Credit Spread Gate (`OptionsHelper` + `decide()`)
```python
from datetime import timedelta
from lumibot.components.options_helper import OptionsHelper
from lumibot.entities import Asset
from lumibot.strategies import Strategy


class FastDecisionPutCreditSpreadGate(Strategy):
    parameters = {"symbol": "SPY", "min_dte": 30, "max_dte": 45, "target_short_delta": -0.20, "wing_width": 5.0, "contracts": 1, "decision_model": "google/gemini-decision-1"}

    def initialize(self):
        self.set_market("NYSE")
        self.sleeptime = "1D"
        self.options_helper = OptionsHelper(self)
        self.vars.last_day = None

    def on_trading_iteration(self):
        today = self.get_datetime().date()
        if self.vars.get("last_day") == today.isoformat():
            return
        spy = Asset(self.parameters["symbol"], asset_type=Asset.AssetType.STOCK)
        if any(p.asset.symbol == spy.symbol and str(p.asset.asset_type) == "option" and abs(float(p.quantity)) > 0 for p in self.get_positions()):
            return
        bars = self.get_historical_prices(spy, 25, "day")
        if bars is None or bars.df is None or len(bars.df) < 10:
            return
        closes = bars.df["close"].dropna()
        price, sma20 = float(closes.iloc[-1]), float(closes.tail(20).mean())
        self.add_line("SPY SMA 20", sma20, color="#3b82f6", asset=spy)
        chains = self.get_chains(spy)
        if not chains:
            return
        expiry = self.options_helper.get_expiration_on_or_after_date(today + timedelta(days=int(self.parameters["min_dte"])), chains, "put", underlying_asset=spy)
        if expiry is None or not (int(self.parameters["min_dte"]) <= (expiry - today).days <= int(self.parameters["max_dte"])):
            return
        short_strike = self.options_helper.find_strike_for_delta(underlying_asset=spy, underlying_price=price, target_delta=float(self.parameters["target_short_delta"]), expiry=expiry, right="put")
        if short_strike is None:
            return
        long_strike = float(short_strike) - float(self.parameters["wing_width"])
        orders = self.options_helper.build_put_vertical_spread_orders(spy, expiry, float(short_strike), long_strike, int(self.parameters["contracts"]))
        if not orders or any(o is None for o in orders):
            return
        self.vars.last_day = today.isoformat()
        decision = self.agents.decide(
            model=self.parameters["decision_model"],
            evidence={"text": "Approve or skip this SPY put credit spread.", "json": {"price": round(price, 2), "sma20": round(sma20, 2), "dte": (expiry - today).days, "short_put": float(short_strike), "long_put": long_strike}},
            questions=[{"type": "choice", "name": "action", "instructions": "Select approve or skip.", "choices": [{"value": "approve", "description": "Open spread."}, {"value": "skip", "description": "Skip entry."}]}],
        )
        if decision.choice("action") != "approve":
            self.add_marker("Spread Skip", price, color="#ef4444", symbol="circle", detail_text="AI skip", asset=spy)
            return
        self.options_helper.execute_orders(orders)
        self.add_marker("Put Credit Spread", price, color="#22c55e", symbol="arrow-up", detail_text=f"{short_strike}/{long_strike}P", asset=spy)
```

### Template C: Point-in-Time News Catalyst Filter (`choice` + `predicate`)
```python
from datetime import timedelta
from lumibot.components.agents import BuiltinTools

def _recent_headlines(self, symbol: str) -> list[str]:
    now = self.get_datetime()
    try:
        tool = BuiltinTools.news.alpaca_news().binder(self, self.agents)
        res = tool.function(symbols=symbol, start=(now - timedelta(days=3)).isoformat(), end=now.isoformat(), limit=5, include_content=False)
        headlines = [str(a.get("headline") or "").strip() for a in (res.get("articles") or []) if a.get("headline")]
        return headlines[:5] or ["unavailable"]
    except Exception:
        return ["unavailable"]
# Pass headlines + breakout stats into self.agents.decide() with choice("action") + predicate("positive_catalyst").
# Enter ONLY if decision.choice("action") == "buy" and float(decision.probability("positive_catalyst")) >= 0.65.
```

### Template D: Score-Weighted Conviction Sizing (`choice` + `predicate` + `score`)
```python
# Pass 3 typed questions in ONE self.agents.decide() call:
# 1) choice("direction"): buy / hold
# 2) predicate("trend_confirmed"): must satisfy float(decision.probability("trend_confirmed")) >= 0.65
# 3) score("conviction"): 4 ordered levels (0..3) -> scale allocation by float(decision.score("conviction"))
alloc = 0.35 if float(decision.score("conviction")) >= 2.2 else 0.15
qty = int((float(self.get_portfolio_value()) * alloc) // last_price)
```

### Template E: Two-Tier Hybrid Fast Gate + Multi-Agent Research/Trader Team
```python
# In initialize(): create researcher (allow_trading=False, allow_network=True, replay_scope="research")
# and sole terminal trader (allow_trading=True, allow_network=False).
# In on_trading_iteration():
decision = self.agents.decide(
    model="google/gemini-decision-1",
    evidence={"text": "Screen SPY/QQQ/TLT/GLD for a high-conviction regime shift.", "json": snapshot},
    questions=[
        {"type": "choice", "name": "action", "instructions": "wake on regime shift or hold on quiet bar",
         "choices": [{"value": "wake", "description": "Wake agent team."}, {"value": "hold", "description": "Stay quiet."}]},
        {"type": "predicate", "name": "regime_shift", "instructions": "High-conviction cross-asset regime shift?"},
    ],
)
if decision.has_refusal or decision.choice("action", default="hold") != "wake" or float(decision.probability("regime_shift", default=0.0)) < 0.70:
    return  # 0 multi-turn agent runs on quiet hold bars!
research = self.agents["macro_researcher"].run(task_prompt="Assess the regime shift.", context={"as_of_date": as_of_date, "snapshot": snapshot})
self.agents["risk_trader"].run(task_prompt="Rebalance within risk limits.", context={"as_of_date": as_of_date, "research": research.summary})
```

### Template F: Kalshi Prediction-Market Edge Gate (Single-`yes`-Quote Rate-Limit Safe)
```python
# In initialize(): self.set_market("24/7"); self.sleeptime = "1H" (or "1D" for slow macro series)
# Discover a focused liquid series (limit=4):
def _discover_markets(self) -> list[dict]:
    source = self.broker.data_source
    if self.is_backtesting and hasattr(source, "kalshi_data"):
        return list(source.kalshi_data.search_markets(
            series_ticker=self.parameters["series"], status="settled", limit=4,
            min_close_ts=int(source.datetime_start.timestamp()),
            max_close_ts=int(source.datetime_end.timestamp()),
        ) or [])
    return list(source.search_markets(series_ticker=self.parameters["series"], status="open", limit=4) or [])

# Fetch ONE quote on outcome="yes" and derive implied NO from 1 - yes_bid:
yes_asset = Asset(ticker, asset_type=Asset.AssetType.PREDICTION_CONTRACT, outcome="yes")
quote = self.get_quote(yes_asset)
implied_yes = float(quote.ask)
implied_no = round(1.0 - float(quote.bid), 4)
decision = self.agents.decide(
    model=self.parameters["decision_model"],
    evidence={"text": f"Estimate true YES probability and wording clarity for {ticker}.",
              "json": {"ticker": ticker, "implied_yes_ask": implied_yes, "implied_no_ask": implied_no}},
    questions=[
        {"type": "choice", "name": "action", "instructions": "Choose BUY_YES, BUY_NO, or SKIP.",
         "choices": [{"value": "BUY_YES", "description": "Edge >= 10pp on YES."},
                     {"value": "BUY_NO", "description": "Edge >= 10pp on NO."},
                     {"value": "SKIP", "description": "Skip low-edge or ambiguous contract."}]},
        {"type": "predicate", "name": "yes_true_prob", "instructions": "Calibrated probability [0..1] that YES settles true."},
        {"type": "score", "name": "resolution_clarity", "instructions": "Rate wording clarity 0 (ambiguous) to 3 (crystal clear).",
         "levels": [{"label": "ambiguous", "description": "Dispute risk."}, {"label": "mixed", "description": "Unclear."},
                    {"label": "clear", "description": "Objective rule."}, {"label": "crystal_clear", "description": "Unambiguous official release."}]},
    ],
)
if decision.has_refusal:
    continue
action = str(decision.choice("action", default="SKIP")).upper()
yes_prob = float(decision.probability("yes_true_prob", default=0.5))
clarity = float(decision.score("resolution_clarity", default=0.0))
# Enter only when clarity >= 2.0 and edge >= min_edge using:
contract = Asset(ticker, asset_type=Asset.AssetType.PREDICTION_CONTRACT, outcome=outcome)  # "yes" or "no"
self.submit_order(self.create_order(contract, qty, Order.OrderSide.BUY))
```

### Template G: Multimodal Chart Vision Gate (`input_image` -> Google `"type": "image"` & OpenAI `input_image`)
```python
# When rendering PNG snapshots with matplotlib on worker threads, ALWAYS set the headless Agg backend BEFORE importing pyplot:
#   import matplotlib
#   matplotlib.use("Agg")
#   import matplotlib.pyplot as plt
# (Or render a pure-Python PNG data URI with zero GUI dependencies.)
# Send the PNG data URI (or raw PNG bytes) beside structured JSON metrics in a single decide() call:
decision = self.agents.decide(
    model=self.parameters["decision_model"],  # google/gemini-decision-1 or OpenAI decisions model
    evidence=[
        {"type": "input_text", "text": f"Inspect this {symbol} breakout chart snapshot."},
        {"type": "input_json", "data": {"symbol": symbol, "last_price": round(last_px, 2), "orh": round(orh, 2), "orl": round(orl, 2)}},
        {"type": "input_image", "image_url": chart_png_data_uri},  # normalized to Google "type":"image" and OpenAI "input_image"
    ],
    questions=[
        {"type": "choice", "name": "action", "instructions": "Choose LONG_BREAKOUT, SHORT_BREAKDOWN, or SKIP.",
         "choices": [{"value": "LONG_BREAKOUT", "description": "Clean long."}, {"value": "SHORT_BREAKDOWN", "description": "Clean short."}, {"value": "SKIP", "description": "Skip."}]},
        {"type": "predicate", "name": "clean_structure", "instructions": "Does the chart image show clean breakout structure?"},
        {"type": "score", "name": "contracts", "instructions": "Score size from 0 (1x) to 2 (3x).",
         "levels": [{"label": "1x", "description": "1 contract."}, {"label": "2x", "description": "2 contracts."}, {"label": "3x", "description": "3 contracts."}]},
    ],
)
if decision.has_refusal:
    return
```

### Template H: Dual-Provider Consensus (OpenAI + Google `decisions` Parity & Refusal Guard)
```python
# Call BOTH the OpenAI decisions-tagged model id (from CURRENT AI MODELS) AND google/gemini-decision-1
# with the exact same portable evidence and choice/predicate/score questions:
openai_dec = self.agents.decide(model=self.parameters["openai_model"], evidence=evidence, questions=questions)
google_dec = self.agents.decide(model=self.parameters["google_model"], evidence=evidence, questions=questions)
if openai_dec.has_refusal or google_dec.has_refusal:
    return  # Fail closed if either provider refuses any sub-question
both_buy = (
    openai_dec.choice("action", default="hold") == "buy"
    and google_dec.choice("action", default="hold") == "buy"
    and float(openai_dec.probability("trend_confirmed", default=0.0)) >= min_prob
    and float(google_dec.probability("trend_confirmed", default=0.0)) >= min_prob
)
if not both_buy:
    return
avg_score = (float(openai_dec.score("conviction", default=0.0)) + float(google_dec.score("conviction", default=0.0))) / 2.0
```
