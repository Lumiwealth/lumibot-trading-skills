# ruff: noqa: E501, RUF012
"""Resting limit entries on both sides, one cancels the other, then a plain target and stop. Complete and tested: copy it whole, change only `parameters`.

Each check (`sleeptime`, default every minute) while flat: cancel this bot's old entries, then rest a
buy limit `entry_offset` below the last price and a sell limit `entry_offset` above it, `quantity` each.
When one entry fills, the other entry is canceled and two plain exit orders go in: a target limit
`target_points` away and a stop `stop_points` away (no order_class, so it works on brokers with no
native bracket or OCO). When one exit fills, the other exit is canceled. A position with no working
exits gets them placed again on the next check. Distances are in price points.

Limits: entries are re-priced from the last price at every check while flat (`sleeptime`, default
1 minute). Each side is `quantity` contracts or shares (default 1). Target `target_points` and stop
`stop_points` (default 5 and 10) are measured from the entry fill price. Between checks the exits
rest at the broker; a fill on both entries in the same moment can leave one extra fill, which the
next check protects with its own exits. Stopping the bot cancels its working orders and leaves the position.
"""
import math
from typing import Any

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class RestingLimitsScalper(Strategy):
    parameters = {
        "symbol": "MNQ",
        "asset_type": "cont_future",  # "cont_future", "stock", "crypto"
        "quantity": 1,
        "entry_offset": 5.0,  # buy this far below, sell this far above the last price
        "target_points": 5.0,
        "stop_points": 10.0,
        "sleeptime": "1M",
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.asset = Asset(p["symbol"], asset_type=p["asset_type"])
        if p["asset_type"] in ("cont_future", "future"):
            # Temporary: LumiBot's us_futures live loop crashes on ProjectX (fix 0cbad8ffd on
            # version/4.6.84). Remove this line and use "us_futures" once that is released.
            self.set_market("24/7")
        self.sleeptime = p["sleeptime"]
        self.vars.entries = []  # ids of this bot's working entry orders
        self.vars.exits = []  # ids of this bot's working exit orders
        self.vars.side = None  # "buy" or "sell" while a position is open
        self.vars.entry_price = None
        self.vars.held = 0.0

    def _active(self, ids: list) -> list:
        found = []
        for identifier in ids:
            order = self.get_order(identifier)
            if order is not None and order.is_active():
                found.append(order)
        return found

    def _submit(self, orders: list) -> list:
        placed = self.submit_order(orders)
        placed = placed if isinstance(placed, list) else orders
        return [str(o.identifier) for o in placed if o is not None and o.identifier is not None]

    def _place_exits(self) -> None:
        p = self.get_parameters()
        price = float(self.vars.entry_price)
        if self.vars.side == "buy":
            exit_side, target, stop = Order.OrderSide.SELL, price + p["target_points"], price - p["stop_points"]
        else:
            exit_side, target, stop = Order.OrderSide.BUY, price - p["target_points"], price + p["stop_points"]
        qty = self.vars.held
        self.vars.exits = self._submit([
            self.create_order(self.asset, qty, exit_side, limit_price=target, time_in_force="gtc"),
            self.create_order(self.asset, qty, exit_side, stop_price=stop, time_in_force="gtc"),
        ])
        self.add_line("Target", float(target), color="green", detail_text=f"Target {target:g}", asset=self.asset)
        self.add_line("Stop", float(stop), color="red", detail_text=f"Stop {stop:g}", asset=self.asset)
        self.log_message(f"Exits placed: target {target:g}, stop {stop:g}")

    def on_trading_iteration(self) -> None:
        p = self.get_parameters()
        if self.vars.held > 0:
            if not self._active(self.vars.exits):
                self._place_exits()
            return
        working = self._active(self.vars.entries)
        for order in working:
            self.cancel_order(order)
        if working:
            return  # cancels are confirmed by the broker; new entries go in at the next check
        price = self.get_last_price(self.asset)
        if price is None or not math.isfinite(float(price)):
            return
        price = float(price)
        buy_px, sell_px = price - p["entry_offset"], price + p["entry_offset"]
        self.add_line("Buy Limit", buy_px, color="green", style="dashed",
                      detail_text=f"-{p['entry_offset']:g} pts", asset=self.asset)
        self.add_line("Sell Limit", sell_px, color="red", style="dashed",
                      detail_text=f"+{p['entry_offset']:g} pts", asset=self.asset)
        self.vars.entries = self._submit([
            self.create_order(self.asset, p["quantity"], Order.OrderSide.BUY,
                              limit_price=buy_px, time_in_force="gtc"),
            self.create_order(self.asset, p["quantity"], Order.OrderSide.SELL,
                              limit_price=sell_px, time_in_force="gtc"),
        ])

    def on_filled_order(self, position: Any, order: Any, price: float, quantity: float, multiplier: float) -> None:
        identifier = str(order.identifier)
        if identifier in self.vars.entries:
            for other in self._active([i for i in self.vars.entries if i != identifier]):
                self.cancel_order(other)
            self.vars.entries = []
            self.vars.side = "buy" if "buy" in str(order.side).lower() else "sell"
            self.vars.entry_price = float(price)
            self.vars.held = float(quantity)
            self.add_marker("Entry Fill", float(price),
                            color="green" if self.vars.side == "buy" else "red",
                            symbol="arrow-up" if self.vars.side == "buy" else "arrow-down",
                            detail_text=f"{self.vars.side.upper()} {quantity:g} @ {float(price):g}",
                            asset=self.asset)
            self._place_exits()
        elif identifier in self.vars.exits:
            for other in self._active([i for i in self.vars.exits if i != identifier]):
                self.cancel_order(other)
            self.vars.exits = []
            self.vars.held = 0.0
            self.vars.side = None
            self.vars.entry_price = None
            self.add_marker("Exit Fill", float(price), color="blue", symbol="star",
                            detail_text=f"Exit @ {float(price):g}", asset=self.asset)

    def on_abrupt_closing(self) -> None:  # bot stopped: its orders go, the position stays
        self.cancel_open_orders()


if __name__ == "__main__":
    if IS_BACKTESTING:
        RestingLimitsScalper.backtest(datasource_class=None, benchmark_asset=None)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]

        trader = Trader()
        trader.add_strategy(RestingLimitsScalper())
        trader.run_all()
