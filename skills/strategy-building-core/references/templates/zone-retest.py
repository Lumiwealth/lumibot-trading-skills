# ruff: noqa: E501, RUF012
"""Supply/demand zone, directional impulse, then its first completed-bar retest.

Save this complete ready file with sourceResourceKey and configure parameters.
A small base candle must precede the requested move within push_bars candles;
the move may span several candles. The first later candle overlapping the base
is the only entry opportunity. An earlier return or break through the far edge
invalidates that zone. Stop and impulse-extreme target are frozen at entry.
The sign-based finder reuses the supply/demand journey references; native
brackets and the ordered-retracement asset's fill/pair policy protect entries.

Limits: fixed native quantity (shares, coins or venue contracts), one position,
no scale-out or leverage/sizing conversion. max_base_range, push_bars and
stop_buffer are explicit assumptions to set for the customer. Completed bars
can enter later than an intrabar touch. A gap or rejected stop can exceed the
planned loss. Verify venue units, tick sizes and native order support. Perpetual
exits are reduce-only siblings; partial exits wait for confirmed cancellation
before resizing. Consumed base timestamps stay in strategy state across windows.
Stopping the bot cancels its stop and target; the position stays open.
"""
from datetime import timedelta
from typing import Any

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


def first_zone_retest(candles: "Any", direction: str, max_base_range: float,
                      push_points: float, push_bars: int, stop_buffer: float,
                      consumed: list[str] | tuple[str, ...] = ()) -> dict[str, "Any"] | None:
    """Newest eligible base: impulse first, then one later return; no lookahead."""
    if len(candles) < 3:
        return None
    sign = 1 if direction == "long" else -1
    highs, lows, closes = (candles[name].values for name in ("high", "low", "close"))
    last = len(candles) - 1
    for base in range(last - 2, -1, -1):
        key = str(candles.index[base])
        if key in consumed or highs[base] - lows[base] > max_base_range:
            continue
        edge = highs[base] if sign > 0 else lows[base]
        confirmed = next((j for j in range(base + 1, min(base + 1 + push_bars, last))
                          if sign * (closes[j] - edge) >= push_points), None)
        if confirmed is None:
            continue
        departure = range(base + 1, confirmed + 1)
        if any(lows[j] < lows[base] if sign > 0 else highs[j] > highs[base] for j in departure):
            continue  # a failed base cannot be revived by a later impulse
        # The departure candles are not a later return. After confirmation,
        # any prior touch consumes the opportunity, including an invalidation.
        prior = range(confirmed + 1, last)
        if sign > 0:
            if any(lows[j] <= highs[base] for j in prior) or lows[last] < lows[base]:
                continue
            touches = lows[last] <= highs[base] and highs[last] >= lows[base]
            stop, target = float(lows[base]) - stop_buffer, float(max(highs[base + 1:last]))
            valid = stop < closes[last] < target
        else:
            if any(highs[j] >= lows[base] for j in prior) or highs[last] > highs[base]:
                continue
            touches = highs[last] >= lows[base] and lows[last] <= highs[base]
            stop, target = float(highs[base]) + stop_buffer, float(min(lows[base + 1:last]))
            valid = target < closes[last] < stop
        if touches and valid and stop > 0 and target > 0:
            return {"key": key, "side": "buy" if sign > 0 else "sell", "stop": stop,
                    "target": target, "low": float(lows[base]), "high": float(highs[base])}
    return None


class ZoneRetest(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # stock (also ETFs), crypto, cont_future, crypto_future
        "quote_symbol": "USD",  # actual venue quote, e.g. USDT for ETHUSDT perpetual
        "direction": "long",  # long demand zone, or short supply zone
        "bar_size": "60 minutes",
        "bar_minutes": 60,
        "lookback": 48,
        "max_base_range": 6.0,
        "push_points": 30.0,
        "push_bars": 2,  # maximum candles in the departure; not a one-bar requirement
        "stop_buffer": 4.0,
        "quantity": 1,
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.sleeptime = f"{p['bar_minutes']}M"
        kind = p["asset_type"]
        if kind in {"crypto", "crypto_future"}:
            self.set_market("24/7")
        elif kind == "cont_future":
            self.set_market("us_futures")
        self.vars.asset = Asset(p["symbol"], asset_type=kind)
        self.vars.trade_asset = self.vars.asset
        self.vars.quote = (Asset(p["quote_symbol"], asset_type="forex" if p["quote_symbol"] == "USD" else "crypto")
                           if kind in {"crypto", "crypto_future"} else None)
        self.vars.entry = None
        self.vars.plan = None
        self.vars.consumed = []
        self.vars.pairs = []
        self.vars.reconciling = False
        self.vars.iteration = 0

    @staticmethod
    def _same(a: "Any", b: "Any") -> bool:
        return a is b or (a is not None and b is not None and a.identifier == b.identifier)

    def _child(self, quantity: float, index: int) -> "Any":
        plan = self.vars.plan
        extra = ({"stop_price": plan["stop"], "order_type": "stop"} if index == 0 else
                 {"limit_price": plan["target"], "order_type": "limit"})
        return self.create_order(self.vars.trade_asset, quantity, "sell" if plan["side"] == "buy" else "buy",
                                 quote=self.vars.quote, reduce_only=True, **extra)

    def _dispatch(self, pair: dict[str, "Any"], index: int) -> None:
        order = pair["orders"][index]
        pair["sent"].append(order)
        pair["dispatching"] = True
        try:
            result = self.submit_order(order)
            if order.status == "rejected" or (result is not None and getattr(result, "status", None) in {"error", "rejected"}):
                pair["rejected"].add(index)
        finally:
            pair["dispatching"] = False

    def _pair(self, quantity: float) -> None:
        pair = {"remaining": float(quantity), "orders": [self._child(quantity, 0), self._child(quantity, 1)],
                "sent": [], "rejected": set(), "canceling": False, "dispatching": False,
                "retry_generation": None}
        self.vars.pairs.append(pair)
        for index in (0, 1):
            if pair["canceling"]:
                break
            self._dispatch(pair, index)
        self._repair_pairs()

    def _repair_pairs(self) -> None:
        if self.vars.reconciling:
            return
        self.vars.reconciling = True
        try:
            for pair in list(self.vars.pairs):
                if pair["dispatching"]:
                    continue
                if not pair["canceling"]:
                    pair["rejected"].update(index for index, order in enumerate(pair["orders"])
                                            if order in pair["sent"] and order.status in {"error", "rejected"})
                    if pair["rejected"] and pair["retry_generation"] != self.vars.iteration:
                        pair["retry_generation"] = self.vars.iteration
                        for index in list(pair["rejected"]):
                            if pair["canceling"]:
                                break
                            self.log_message("Protective order rejected; retrying its remaining quantity. Check venue errors.")
                            pair["sent"].remove(pair["orders"][index])
                            pair["rejected"].remove(index)
                            pair["orders"][index] = self._child(pair["remaining"], index)
                            self._dispatch(pair, index)
                if not pair["canceling"]:
                    continue
                if any(o.status not in {"fill", "filled", "canceled", "cancelled", "expired", "error", "rejected"}
                       and index not in pair["rejected"]
                       for index, o in enumerate(pair["orders"]) if o in pair["sent"]):
                    continue
                self.vars.pairs.remove(pair)
                if pair["remaining"] > 0:
                    self._pair(pair["remaining"])
        finally:
            self.vars.reconciling = False

    def on_trading_iteration(self) -> None:
        self.vars.iteration += 1  # repeated rejection callbacks cannot resubmit forever
        self._repair_pairs()
        p, asset = self.get_parameters(), self.vars.asset
        position = self.get_position(self.vars.trade_asset)
        if position is not None and float(position.quantity) != 0:
            return
        entry = self.vars.entry
        if entry is not None and entry.status not in {"error", "rejected", "canceled", "expired", "fill", "filled"}:
            return
        if self.vars.pairs or any(o.asset in (asset, self.vars.trade_asset) and o.is_active() for o in self.get_orders()):
            return
        bars = self.get_historical_prices(asset, p["lookback"], p["bar_size"], quote=self.vars.quote)
        if bars is None or bars.df is None or bars.df.empty:
            return
        cutoff = self.get_datetime() - timedelta(minutes=p["bar_minutes"])
        candles = bars.df[bars.df.index <= cutoff].sort_index()
        plan = first_zone_retest(candles, p["direction"], p["max_base_range"], p["push_points"],
                                 p["push_bars"], p["stop_buffer"], self.vars.consumed)
        if plan is None:
            return
        self.vars.plan = plan
        extra = {} if p["asset_type"] == "crypto_future" else {
            "order_class": Order.OrderClass.BRACKET,
            "secondary_stop_price": plan["stop"], "secondary_limit_price": plan["target"]}
        order = self.create_order(asset, p["quantity"], plan["side"], quote=self.vars.quote, **extra)
        self.vars.entry = order
        self.submit_order(order)

    def _fill(self, order: "Any", quantity: float) -> None:
        if self._same(order, self.vars.entry):
            self.vars.trade_asset = order.asset  # keep the filled contract, including dated futures
            if self.vars.plan["key"] not in self.vars.consumed:
                self.vars.consumed.append(self.vars.plan["key"])
            if self.get_parameters()["asset_type"] == "crypto_future":
                self._pair(quantity)
            return
        for pair in list(self.vars.pairs):
            if not any(self._same(order, child) for child in pair["orders"]):
                continue
            pair["remaining"] = max(0.0, pair["remaining"] - float(quantity))
            pair["canceling"] = True
            if self.vars.entry is not None and self.vars.entry.is_active():
                self.cancel_order(self.vars.entry)
            for child in pair["sent"]:
                if child.is_active():
                    self.cancel_order(child)
            self._repair_pairs()
            break

    def on_partially_filled_order(self, position: "Any", order: "Any", price: float,
                                 quantity: float, multiplier: float) -> None:
        self._fill(order, quantity)

    def on_filled_order(self, position: "Any", order: "Any", price: float,
                        quantity: float, multiplier: float) -> None:
        self._fill(order, quantity)

    def on_canceled_order(self, order: "Any") -> None:
        self._repair_pairs()

    def on_error_order(self, order: "Any", error: "Any" = None) -> None:
        self._repair_pairs()

    def on_abrupt_closing(self) -> None:  # bot stopped: its orders go, the position stays
        self.cancel_open_orders()


if __name__ == "__main__":
    p = ZoneRetest.parameters
    extra = {}
    if p["asset_type"] in {"crypto", "crypto_future"}:
        extra["quote_asset"] = Asset(p["quote_symbol"], asset_type="forex" if p["quote_symbol"] == "USD" else "crypto")
    if IS_BACKTESTING:
        ZoneRetest.backtest(datasource_class=None, benchmark_asset=None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(ZoneRetest(**extra))
        trader.run_all()
