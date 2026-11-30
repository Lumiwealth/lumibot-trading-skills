# ruff: noqa: E501, RUF012
"""Long pullback after an ordered low -> later high -> later retracement.

Copy this complete file with sourceResourceKey; change only parameters. Anchors
come from completed native candles, either today's candles or a rolling window.
The latest candle must follow the high, touch the retracement and close above
the low. The entry's stop and target keep those frozen swing prices. Each swing
is traded once. No minimum rally is invented: min_leg_percent defaults to zero.

Limits: long only, fixed native quantity (shares, coins or venue contracts),
no leverage/sizing conversion or scale-out policy. Check the chosen venue's
quantity units, supported stops and minimum price increments. A gap can pass
the stop. Futures use the configured calendar date, not an overnight session.
Perpetual native stop/target siblings use reduce_only and cancel on fills;
replacement after a partial exit waits for confirmed sibling cancellation.
Stopping the bot cancels its stop and target; the position stays open.
"""
from typing import Any

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


def ordered_swing(candles: "Any", retracement: float, min_leg_percent: float = 0.0,
                  stop_buffer_pct: float = 0.0) -> dict[str, "Any"] | None:
    """Return frozen levels only after the low, high and pullback are distinct bars."""
    if len(candles) < 3:
        return None
    low_at = int(candles.low.values.argmin())
    high_at = low_at + int(candles.high.values[low_at:].argmax())
    if not low_at < high_at < len(candles) - 1:
        return None
    low, high = float(candles.low.iloc[low_at]), float(candles.high.iloc[high_at])
    if low <= 0 or high <= low or (high - low) / low * 100 < min_leg_percent:
        return None
    level = high - retracement * (high - low)
    last = candles.iloc[-1]
    if not float(last.low) <= level < high or float(last.close) <= low:
        return None
    return {"key": (str(candles.index[low_at]), str(candles.index[high_at]), low, high),
            "level": level, "stop": low * (1 - stop_buffer_pct), "target": high}


class OrderedRetracement(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # stock/ETF, crypto, cont_future, crypto_future
        "quote_symbol": "USD",  # venue quote, e.g. USDT
        "bar_size": "5 minutes",
        "bar_minutes": 5,  # bar_size duration
        "lookback": 300,
        "today_only": True,  # False: rolling lookback
        "retracement": 0.618,
        "min_leg_percent": 0.0,  # 5.0 = requested 5% rally
        "stop_buffer_pct": 0.0,  # 0.002 = 0.2% below low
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
        self.vars.quote = (Asset(p["quote_symbol"], asset_type="forex" if p["quote_symbol"] == "USD" else "crypto")
                           if kind in {"crypto", "crypto_future"} else None)
        self.vars.entry = None
        self.vars.plan = None
        self.vars.last_setup = None
        self.vars.pairs = []
        self.vars.reconciling = False
        self.vars.repair_generation = 0

    @staticmethod
    def _same(a: "Any", b: "Any") -> bool:
        return a is b or (a is not None and b is not None and a.identifier == b.identifier)

    def _child(self, quantity: float, index: int) -> "Any":
        plan, asset = self.vars.plan, self.vars.asset
        extra = ({"stop_price": plan["stop"], "order_type": "stop"} if index == 0 else
                 {"limit_price": plan["target"], "order_type": "limit"})
        return self.create_order(asset, quantity, "sell", quote=self.vars.quote, reduce_only=True, **extra)

    def _dispatch(self, pair: dict[str, "Any"], index: int) -> None:
        order = pair["orders"][index]
        pair["sent"].append(order)  # reserve before IO
        pair["dispatching"] = True
        try:
            result = self.submit_order(order)
            # Unknown outcomes keep their reservations.
            if order.status in {"error", "rejected"} or (result is not None and getattr(result, "status", None) in {"error", "rejected"}):
                pair["rejected"].add(index)
        finally:
            pair["dispatching"] = False

    def _pair(self, quantity: float) -> None:
        pair = {"remaining": float(quantity), "orders": [self._child(quantity, 0), self._child(quantity, 1)],
                "sent": [], "rejected": set(), "canceling": False, "dispatching": False,
                "repair_generation": -1}
        self.vars.pairs.append(pair)  # reserve before IO
        for index in (0, 1):
            if pair["canceling"]:
                break  # first child may fill now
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
                    if pair["rejected"] and pair["repair_generation"] != self.vars.repair_generation:
                        # Retry once per iteration.
                        pair["repair_generation"] = self.vars.repair_generation
                        for index in list(pair["rejected"]):
                            if pair["canceling"]:
                                break
                            self.log_message("Protective order rejected; retrying once. Check venue errors.")
                            old = pair["orders"][index]
                            pair["sent"].remove(old)
                            pair["rejected"].remove(index)
                            pair["orders"][index] = self._child(pair["remaining"], index)
                            self._dispatch(pair, index)
                if not pair["canceling"]:
                    continue
                if any(o.status not in {"fill", "filled", "canceled", "cancelled", "expired", "error", "rejected"}
                       and index not in pair["rejected"]
                       for index, o in enumerate(pair["orders"]) if o in pair["sent"]):
                    continue  # cancellation unconfirmed
                self.vars.pairs.remove(pair)
                if pair["remaining"] > 0:
                    self._pair(pair["remaining"])
        finally:
            self.vars.reconciling = False

    def on_trading_iteration(self) -> None:
        self.vars.repair_generation += 1
        self._repair_pairs()
        p, asset = self.get_parameters(), self.vars.asset
        position = self.get_position(asset)
        if position is not None and float(position.quantity) != 0:
            return
        entry = self.vars.entry
        if entry is not None and entry.status not in {"error", "rejected", "canceled", "expired", "fill", "filled"}:
            return  # unknown entry stays reserved
        if self.vars.pairs or any(o.asset == asset and o.is_active() for o in self.get_orders()):
            return
        bars = self.get_historical_prices(asset, p["lookback"], p["bar_size"], quote=self.vars.quote)
        if bars is None or bars.df is None or bars.df.empty:
            return
        now = self.get_datetime()
        candles = bars.df[bars.df.index <= now].sort_index()
        if candles.empty:
            return
        # Bar timestamps are openings.
        duration = candles.index[-1].__class__(now) - candles.index[-1]
        if duration.total_seconds() < 60 * p["bar_minutes"]:
            candles = candles.iloc[:-1]
        if p["today_only"]:
            candles = candles[candles.index.date == now.date()]
        plan = ordered_swing(candles, float(p["retracement"]), float(p["min_leg_percent"]),
                             float(p["stop_buffer_pct"]))
        if plan is None or plan["key"] == self.vars.last_setup:
            return
        self.vars.plan = plan
        extra = {} if p["asset_type"] == "crypto_future" else {
            "order_class": Order.OrderClass.BRACKET,
            "secondary_stop_price": plan["stop"], "secondary_limit_price": plan["target"]}
        order = self.create_order(asset, p["quantity"], "buy", quote=self.vars.quote, **extra)
        self.vars.entry = order
        self.submit_order(order)

    def _fill(self, order: "Any", quantity: float) -> None:
        if self._same(order, self.vars.entry):
            self.vars.last_setup = self.vars.plan["key"]
            if self.get_parameters()["asset_type"] == "crypto_future":
                self._pair(quantity)  # protect only this fill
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
    p = OrderedRetracement.parameters
    extra = {}
    if p["asset_type"] in {"crypto", "crypto_future"}:
        extra["quote_asset"] = Asset(p["quote_symbol"], asset_type="forex" if p["quote_symbol"] == "USD" else "crypto")
    if IS_BACKTESTING:
        OrderedRetracement.backtest(datasource_class=None, benchmark_asset=None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(OrderedRetracement(**extra))
        trader.run_all()
