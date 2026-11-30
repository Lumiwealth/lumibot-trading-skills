# ruff: noqa: E501, RUF012
"""Copy whole, change parameters. Defaults: long-only, one try/session, bracket.
Optional shorts, overnight ranges and dollar limits use provider multipliers
and configured fees. Account limits include open P&L; minute checks cannot stop
gaps/delays exceeding limits. Targets use range height or target_from_stop.
"""
import math
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

NEW_YORK = ZoneInfo("America/New_York")


def _minutes(clock: str) -> int:
    hour, minute = clock.split(":")
    return int(hour) * 60 + int(minute)


class OpeningRangeBreakout(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # stock, cont_future, crypto
        "session_open": "09:30", "session_close": "16:00",  # NY
        "range_minutes": 15,
        "target_r": None,
        "flat_minutes_before_close": 5,
        "allocation": 0.95,
        "quantity": None,
        "allow_short": False, "one_trade_per_day": True,
        "use_stop": True, "target_from_stop": False,
        "risk_per_trade": None,  # USD
        "round_trip_fee_per_contract": 0.0,
        "daily_loss_limit": None, "peak_drawdown_limit": None,
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.sleeptime = "1M"
        if p["asset_type"] == "cont_future":
            self.set_market("us_futures")
        elif p["asset_type"] == "crypto":
            self.set_market("24/7")
        self.vars.asset = Asset(p["symbol"], asset_type=p["asset_type"])
        self.vars.tried_on = None
        self.vars.exit_pending = False
        self.vars.day, self.vars.peak, self.vars.entry_id = None, None, None
        self.vars.halted, self.vars.account_halted, self.vars.last_direction = False, False, 0
        self.vars.quote = (Asset("USD", asset_type=Asset.AssetType.FOREX) if p["asset_type"] == "crypto" else None)

    def _entry_quantity(self, price: float, stop: float, room: float) -> float:
        p = self.get_parameters()
        risk = abs(price - stop) * float(self.vars.asset.multiplier)
        risk += float(p["round_trip_fee_per_contract"])
        quantity = p["quantity"]
        if p["risk_per_trade"] is not None:
            sized = math.floor(float(p["risk_per_trade"]) / risk) if risk > 0 else 0
            quantity = min(sized, float(quantity)) if quantity is not None else sized
        elif quantity is None and p["asset_type"] == "cont_future":
            quantity = 1.0
        if quantity is not None:
            return float(quantity) if not p["use_stop"] or quantity * risk <= room else 0.0
        budget = min(float(self.cash), float(self.portfolio_value) * float(p["allocation"]))
        units = budget / (price * 1.005)
        return math.floor(units * 1000) / 1000 if p["asset_type"] == "crypto" else float(math.floor(units))

    def _bounds(self, now: datetime) -> tuple[datetime, datetime, datetime]:
        p = self.get_parameters()
        opening, closing = _minutes(p["session_open"]), _minutes(p["session_close"])
        start = now.replace(hour=opening // 60, minute=opening % 60, second=0, microsecond=0)
        if now < start:
            start -= timedelta(days=1)
        end = start + timedelta(minutes=int(p["range_minutes"]))
        close = end.replace(hour=closing // 60, minute=closing % 60)
        if close <= end:
            close += timedelta(days=1)
        return start, end, close

    def _opening_range(self, start: datetime, end: datetime) -> tuple[float, float] | None:
        p = self.get_parameters()
        length = int(p["range_minutes"])
        elapsed = int((self.get_datetime().astimezone(NEW_YORK) - start).total_seconds() / 60)
        bars = self.get_historical_prices(self.vars.asset, max(length, elapsed + 1), "minute", quote=self.vars.quote)
        if bars is None or bars.df is None or bars.df.empty:
            return None
        frame = bars.df
        index = frame.index.tz_convert(NEW_YORK)
        opening = frame.loc[(index >= start) & (index < end)]
        if len(opening) < length:
            return None
        return float(opening["high"].max()), float(opening["low"].min())

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        now = self.get_datetime().astimezone(NEW_YORK)
        start, end, close = self._bounds(now)
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        if not held:
            self.vars.exit_pending = False
        flatten = now >= close - timedelta(minutes=int(p["flat_minutes_before_close"]))
        if start <= now <= close:
            value = float(self.get_portfolio_value())
            if self.vars.day != end.date():
                self.vars.day, self.vars.day_start = end.date(), value
                self.vars.halted, self.vars.last_direction = False, 0
            self.vars.peak = max(float(self.vars.peak or value), value)
            daily_room = (float(p["daily_loss_limit"]) - (self.vars.day_start - value) if p["daily_loss_limit"] is not None else math.inf)
            peak_room = (float(p["peak_drawdown_limit"]) - (self.vars.peak - value) if p["peak_drawdown_limit"] is not None else math.inf)
            self.vars.halted = self.vars.halted or daily_room <= 0
            self.vars.account_halted = self.vars.account_halted or peak_room <= 0
        else:
            return
        if flatten or self.vars.halted or self.vars.account_halted:
            self.cancel_open_orders()
            if held and not self.vars.exit_pending:
                self.close_position(asset)
                self.vars.exit_pending = True
            return
        session = end.date().isoformat()
        working = [o for o in self.get_orders() if o.is_active()]
        if held or working or (p["one_trade_per_day"] and self.vars.tried_on == session):
            return
        if now < end:
            return
        opening = self._opening_range(start, end)
        price = self.get_last_price(asset, quote=self.vars.quote)
        if opening is None or not price:
            return
        high, low = opening
        self.add_line("Range high", high, color="green", asset=asset)
        self.add_line("Range low", low, color="red", asset=asset)
        direction = 1 if float(price) > high else (-1 if float(price) < low else 0)
        previous, self.vars.last_direction = self.vars.last_direction, direction
        if not direction or high <= low or (direction < 0 and not p["allow_short"]):
            return
        if not p["one_trade_per_day"] and previous == direction:
            return
        stop = low if direction > 0 else high
        quantity = self._entry_quantity(float(price), stop, min(daily_room, peak_room))
        if quantity <= 0:
            return
        distance = abs(float(price) - stop) if p["target_from_stop"] else high - low
        target = float(price) + direction * float(p["target_r"]) * distance if p["target_r"] else None
        protection = ({"order_class": Order.OrderClass.BRACKET, "secondary_stop_price": stop,
                       "secondary_limit_price": target} if p["use_stop"] else {})
        order = self.create_order(asset, quantity, "buy" if direction > 0 else "sell", quote=self.vars.quote, **protection)
        self.vars.entry_id, self.vars.entry_session = order.identifier, session
        self.submit_order(order)
        self.add_marker("Range break", float(price), color="green" if direction > 0 else "red", symbol="arrow-up" if direction > 0 else "arrow-down", asset=asset)

    def on_filled_order(self, position: "Any", order: "Any", price: float,
                        quantity: float, multiplier: float) -> None:
        if order.identifier == self.vars.entry_id and quantity > 0:
            self.vars.tried_on = self.vars.entry_session

    def on_abrupt_closing(self) -> None:  # bot stopped: its orders go, the position stays
        self.cancel_open_orders()


if __name__ == "__main__":
    if IS_BACKTESTING:
        kind = OpeningRangeBreakout.parameters["asset_type"]
        extra = {}
        if kind == "cont_future":
            fee = TradingFee(per_contract_fee=0.50)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee]}
        elif kind == "crypto":
            fee = TradingFee(percent_fee=0.001)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee],
                     "quote_asset": Asset("USD", asset_type=Asset.AssetType.FOREX)}
        OpeningRangeBreakout.backtest(datasource_class=None,
                       benchmark_asset="SPY" if kind == "stock" else None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(OpeningRangeBreakout())
        trader.run_all()
