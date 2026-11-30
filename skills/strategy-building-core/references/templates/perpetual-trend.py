# ruff: noqa: E501, RUF012
"""Long and short perpetual trend bot: average cross, Supertrend or breakout.

Save this complete ready file and set `parameters`. It shows the three things
that went wrong in real perpetual builds:
1. The wallet is the settlement currency. A USDT perpetual is margined in USDT,
   so the backtest quote_asset is Asset("USDT", crypto), not USD.
2. The bot holds one signed position. A flip closes it first and opens the other
   side on the next bar, so the new position is never refused for margin. Size it
   below the full account (account_fraction) for fees and price gaps.
3. The percent stop here is checked once per bar by the strategy. It does not
   protect between runs; a resting reduce-only stop order at the venue does.

mode: "sma_cross" (long fast above slow, short below), "supertrend", "breakout"
(long above the highest high of the last breakout_n bars, short below the lowest
low, otherwise hold). Funding and fees are charged by the backtest. Backtest
windows must end on or before the last day the data source has published.

Funding times: `flat_before_funding_utc` (for example [0, 8, 16], the UTC hours most
venues settle funding) closes the position in the hour before each one and re-enters
after it when the signal still holds.

Limits: the bot cannot see the next funding rate, so with `flat_before_funding_utc` it
closes before every funding time, also when it would have been paid, and gets back in
after it. The percent stop
is checked once an hour by the bot and is not an order resting at the venue.
"""
from datetime import timezone
from decimal import Decimal
from typing import Any

import numpy as np
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


def supertrend_direction(df: Any, length: int = 10, mult: float = 3.0) -> int:
    """Last Supertrend direction: 1 (long), -1 (short) or 0 (not enough bars)."""
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    n = len(c)
    if n < length + 2:
        return 0
    prev_close = np.roll(c, 1)
    prev_close[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_close), np.abs(l - prev_close)))
    atr = np.empty(n)
    atr[:length] = tr[:length].mean()
    for i in range(length, n):
        atr[i] = (atr[i - 1] * (length - 1) + tr[i]) / length
    mid = (h + l) / 2
    upper, lower = mid + mult * atr, mid - mult * atr
    direction, final_up, final_low = 1, upper[length - 1], lower[length - 1]
    for i in range(length, n):
        final_up = upper[i] if (upper[i] < final_up or c[i - 1] > final_up) else final_up
        final_low = lower[i] if (lower[i] > final_low or c[i - 1] < final_low) else final_low
        if direction == 1 and c[i] < final_low:
            direction = -1
        elif direction == -1 and c[i] > final_up:
            direction = 1
    return direction


class PerpetualTrend(Strategy):
    parameters = {
        "symbol": "ETHUSDT", "timeframe": "1 hour", "mode": "sma_cross", "leverage": 2,
        "account_fraction": 0.95, "allow_short": True, "fast": 168, "slow": 720,
        "st_length": 10, "st_mult": 3.0, "breakout_n": 20, "stop_percent": 8.0,
        "flat_before_funding_utc": None,
    }

    def initialize(self) -> None:
        self.set_market("24/7")
        p: Any = self.parameters
        self.sleeptime = "1D" if p["timeframe"] == "1 day" else "1H"
        self.perp = Asset(p["symbol"], asset_type=Asset.AssetType.CRYPTO_FUTURE, leverage=int(p["leverage"]))
        self.vars.entry = None
        self.vars.blocked_side = 0

    def _target_side(self, df: Any, side: int) -> int:
        p: Any = self.parameters
        close = df["close"].astype(float)
        if p["mode"] == "sma_cross":
            fast, slow = float(close.iloc[-int(p["fast"]):].mean()), float(close.iloc[-int(p["slow"]):].mean())
            # On the average (a flat market) neither side is signalled: keep what is held.
            return 1 if fast > slow else (-1 if fast < slow else side)
        if p["mode"] == "supertrend":
            return supertrend_direction(df, int(p["st_length"]), float(p["st_mult"])) or side
        n = int(p["breakout_n"])
        high = float(df["high"].astype(float).iloc[-n - 1:-1].max())
        low = float(df["low"].astype(float).iloc[-n - 1:-1].min())
        last = float(close.iloc[-1])
        return 1 if last > high else (-1 if last < low else side)

    def on_trading_iteration(self) -> None:
        p: Any = self.parameters
        v = self.vars
        if any(order.is_active() for order in self.get_orders()):
            return
        bars = self.get_historical_prices(self.perp, max(int(p["slow"]), int(p["breakout_n"]), 150) + 5, p["timeframe"])
        needed = int(p["breakout_n"]) + 2 if p["mode"] == "breakout" else int(p["slow"])
        if bars is None or bars.df is None or len(bars.df) < needed:
            return
        price = self.get_last_price(self.perp)
        if not price:
            return
        price = float(price)
        position = self.get_position(self.perp)
        quantity = float(position.quantity) if position else 0.0
        side = 1 if quantity > 0 else (-1 if quantity < 0 else 0)
        want = self._target_side(bars.df, side)
        if want < 0 and not p["allow_short"]:
            want = 0
        hours = p["flat_before_funding_utc"]
        if hours and (self.get_datetime().astimezone(timezone.utc).hour + 1) % 24 in hours:
            if side:
                self._move_to(0, quantity, price)
            return
        if side and v.entry and p["stop_percent"] > 0 and (price / v.entry - 1) * 100 * side <= -p["stop_percent"]:
            v.blocked_side = side  # after a stop, wait for the signal to change side
            self._move_to(0, quantity, price)
            return
        if v.blocked_side and want != v.blocked_side:
            v.blocked_side = 0
        if want == v.blocked_side and want != 0:
            want = 0
        if want != side:
            self._move_to(want, quantity, price)

    def _move_to(self, want: int, quantity: float, price: float) -> None:
        """One order from the current signed quantity to the wanted side (+1, -1 or 0)."""
        p: Any = self.parameters
        if want and quantity and (quantity > 0) != (want > 0):
            want = 0  # a flip closes first and opens the other side on the next bar
        target = 0.0
        if want:
            target = want * round(float(self.get_portfolio_value()) * p["account_fraction"] * p["leverage"] / price, 3)
        delta = round(target - quantity, 3)
        if abs(delta) < 0.001:
            return
        self.submit_order(self.create_order(self.perp, Decimal(str(abs(delta))), "buy" if delta > 0 else "sell"))
        self.vars.entry = price if want else None


if __name__ == "__main__":
    if IS_BACKTESTING:
        usdt = Asset("USDT", asset_type=Asset.AssetType.CRYPTO)  # the wallet is the settlement currency
        fee = TradingFee(percent_fee=0.0006)
        PerpetualTrend.backtest(datasource_class=None, quote_asset=usdt, benchmark_asset=None,
                                buy_trading_fees=[fee], sell_trading_fees=[fee])
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(PerpetualTrend(quote_asset=Asset("USDT", asset_type=Asset.AssetType.CRYPTO)))
        trader.run_all()
