## US Equity Extended-Hours Strategies

This section is mandatory whenever the user asks for US stock or ETF trading
before the regular open, after the regular close, pre-market, post-market, or
overnight.

For a narrower entry window inside the strategy's existing session, edit the
existing window's bounds and keep its input type, clock conversion and caller.
The extended-hours setup below applies when the requested window crosses a
session boundary. A narrower window does not change pending-order management.

- For a scheduled US equity/options strategy that must run data preparation
  after the exchange closes but submit orders only during regular hours,
  `self.set_market("24/7")` is the preferred LumiBot wake/calendar setting. It
  lets ordinary scheduled strategy iterations run after hours. It is not the
  default for ordinary equity strategies and is not permission to trade at all
  hours.
- When using `self.set_market("24/7")` for this pattern, do not use
  `self.broker.is_market_open()` as the order-safety check because the configured
  broker market is intentionally continuous. Compute the real session from a
  separate timezone-aware US exchange calendar, then require that gate before
  every submit, cancel, modify, close, or cleanup operation. Data fetching,
  scoring, and durable plan persistence may run outside that gate.
- Persist after-hours plans and idempotency state through BotSpot's scheduled
  state backend, not process memory alone. A later scheduled task must load the
  same plan identity and reconcile broker positions and orders before acting. If
  a planned execution is missed because of a holiday, unexpected closure,
  failed task, or incomplete ladder, keep the plan pending and allow the next
  valid regular-session invocation to continue it. Never silently recapture and
  reorder symbols to hide missing state.
- Keep this behavior in strategy code and ordinary scheduled invocations. Do not
  add a customer-specific LumiBot lifecycle, global framework event, or hidden
  runtime override to implement after-hours preparation.
- Separate four concerns in the saved code: framework wake/calendar behavior,
  the broker's supported session window, current quote availability, and order
  eligibility. `set_market("24/7")`, `set_market("24/5")`, descriptive flags,
  or disabled sleeps can keep the strategy loop awake; none of them proves that
  the selected broker can quote or execute the requested symbol at that time.
- Separate the requested decision clock from the permitted execution session.
  An exact HH:MM decision means that local calendar minute, once per eligible
  day; do not replace it with any later time after HH:MM unless the user asked
  for catch-up. Guard each reachable order-submission path with the actual
  timezone-aware exchange session/calendar. Preserve an explicitly requested
  entry-time restriction at entries, but do not silently extend a signal's
  evaluation minute to every protective exit or other order. Preserve the
  user's distinct exit and risk-reduction requirements.
- Use a maintained exchange calendar for trading-day and session boundaries,
  including observed holidays that cross a year boundary and early closes.
  A hand-written weekday/holiday list is not equivalent to the exchange schedule.
  Declare any required calendar package in the strategy requirements and preserve
  the separate 24/7 wake calendar for assets that need it.
- Use an explicit timezone-aware session guard. When Schwab is named, default to
  its standard equity sessions: pre-market `07:00-09:25 ET`, regular
  `09:30-16:00 ET`, and after-hours `16:05-20:00 ET`. Do not generate or claim
  pre-`07:00 ET` Schwab Trader API execution merely because Schwab advertises
  24/5 trading on thinkorswim. That exact BotSpot/LumiBot API capability needs
  separate source-backed live proof. Convert `self.get_datetime()` with
  `ZoneInfo("America/New_York")` before comparing session times; do not compare a
  raw datetime's clock fields and merely label them ET. Preserve the
  `09:25-09:30 ET` and `16:00-16:05 ET` gaps; a single continuous `07:00-20:00`
  guard is not equivalent to the three supported sessions.
- For the current decision price, call `self.get_quote(asset)` before historical
  bars. Require a usable bid and ask, validate that the quote timestamp is fresh
  enough for the strategy cadence, and reject a spread wider than the
  strategy's explicit risk threshold. `get_last_price()` is a fallback and may
  be stale. Do not use the latest one-minute bar close as if it were the live
  executable price. For Schwab, prefer the actual `bid_time`, `ask_time`, or
  `quote_time` carried by the quote when checking freshness; do not treat a
  locally synthesized fallback timestamp as proof that the broker quote is
  fresh. If history is subsequently incomplete, log that the live quote worked
  but signal context is incomplete. These quote checks are live-only: a backtest
  quote is rebuilt from bars without broker timestamps, so skip them when
  `self.is_backtesting` and price from the bar, or every backtest bar is
  rejected.
- Use `get_historical_prices()` for the requested lookback context, such as the
  prior 15 completed minute highs. Request a wide enough window to survive a
  minute with no trade. An empty one-minute candle request does not prove that
  the broker's quote endpoint has no current market data. If the signal itself
  needs bars and the lookback is still incomplete, log that the signal context
  is incomplete; do not misreport a total pricing outage.
- Outside the regular US equity session, use `create_order(...)` plus
  `submit_order(...)` with an explicit `limit_price` for entries and exits.
  Never generate a market order for an extended-hours stock trade. Schwab,
  Alpaca, and Tradier require limit orders for their extended-hours equity
  sessions; IBKR's regular Outside-RTH support is more nuanced, but limit orders
  remain the safe broker-generic default and are required for its overnight
  equity session.
- A limit price alone does not select the extended session on every broker.
  Apply the named integration's routing contract:
  - Schwab: LumiBot currently maps simple stock limit orders to Schwab
    `SEAMLESS`; market orders map to `NORMAL`.
  - Alpaca: set the order's broker custom parameter `extended_hours=True` and
    use `day` or `gtc`; Alpaca rejects other extended-hours order/TIF shapes.
  - Tradier: use an equity limit order with `time_in_force="pre"` or
    `time_in_force="post"` for the intended session. Do not use `day` and assume
    it selects extended hours. Tradier's current official pages disagree on the
    exact pre-market opening time, so do not hardcode an unverified start.
  - IBKR: standard Outside-RTH and the separate Overnight destination require
    broker routing attributes in addition to price. Do not promise IBKR
    extended execution unless the active LumiBot adapter is proven to serialize
    the required Outside-RTH/overnight setting; a limit order by itself is not
    proof.
- Do not generate a bracket, OCO, OTO, trailing-stop, or stop-order child for an
  extended-hours stock trade unless the named broker's exact API path has been
  proven to support every child outside regular hours. A limit parent does not
  make a stop or market child extended-hours eligible. For a broker-generic
  pre-market strategy, monitor take-profit and stop thresholds in strategy code
  and submit a bounded marketable limit exit from a fresh quote when a threshold
  is reached. Revalidate the quote used to price the exit. Do not replace a
  previously validated quote with a second unchecked `get_quote()` result inside
  the exit helper.
- Before any entry submit, reconcile the exact tracked order with
  `self.get_order(order_id)` when available and check same-asset open orders with
  `self.get_orders(statuses=Order.ACTIVE_STATUSES)`. A submitted, open, new, or
  partially filled same-asset entry blocks another entry. Filter by the exact
  asset or contract so unrelated and terminal orders do not block trading.
- Treat HTTP or tool-level submission success as transport acknowledgement, not
  as a fill. Store the returned order identifier, but set entry basis, counters,
  markers, profit targets, stops, and position-owned state only from confirmed
  fill evidence such as `on_filled_order` or a refreshed filled order. Clear or
  retry tracked state only after a confirmed terminal error, rejection,
  cancellation, or expiration, using a bounded cooldown. Apply the same
  fill-based rule to exits; do not clear position state merely because a sell
  was submitted. In particular, do not assign `entry_price`, take-profit, stop,
  held-position flags, or trade counters in the branch immediately following
  `submit_order(...)`; submission-time signal timestamps and the returned order
  identifier are not position state.
- A historical smoke backtest can validate syntax, control flow, order type,
  duplicate-entry protection, and basic signal behavior at any time of day. It
  cannot prove that Schwab is returning fresh quotes or accepting an order in a
  live extended-hours session. State that live proof boundary clearly.

Use a small broker-generic validation helper instead of burying these checks
after historical-data early returns. Adapt thresholds to the strategy cadence:

```python
from datetime import timezone
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

def _fresh_equity_quote(self, asset, max_age_seconds=30):
    quote = self.get_quote(asset)  # Must happen before historical-bar requests.
    if quote is None:
        return None
    if self.is_backtesting:
        # Backtest quotes are rebuilt from bars and never carry bid_time,
        # ask_time, or quote_time, with any data provider. Freshness and
        # spread checks are live-only; the backtest prices from the bar.
        return quote if quote.price is not None else None
    if quote.bid is None or quote.ask is None:
        return None
    bid, ask = float(quote.bid), float(quote.ask)
    if bid <= 0 or ask <= 0 or ask < bid:
        return None

    broker_times = [
        value
        for value in (quote.bid_time, quote.ask_time, quote.quote_time)
        if value is not None
    ]
    if not broker_times:
        return None  # Do not use Quote.timestamp's local fallback as broker proof.
    broker_time = max(broker_times)
    if broker_time.tzinfo is None:
        broker_time = broker_time.replace(tzinfo=timezone.utc)
    now_utc = self.get_datetime().astimezone(timezone.utc)
    if abs((now_utc - broker_time.astimezone(timezone.utc)).total_seconds()) > max_age_seconds:
        return None
    return quote

def _now_et(self):
    return self.get_datetime().astimezone(NEW_YORK)
```

After this helper returns a fresh quote, request the historical lookback. If the
lookback is incomplete, log that quote pricing is available but the signal lacks
enough completed bars. In live trading the missing-time branch must fail
closed: do not write `if broker_times: validate_age` and then accept the quote
when the list is empty. A live quote with no `bid_time`, `ask_time`, or
`quote_time` cannot prove freshness and must skip the trade. In a backtest those
fields never exist, which is why the helper returns the bar-based quote before
any live-only check.

