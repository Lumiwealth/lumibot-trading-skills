# ruff: noqa: E501, RUF012
"""Sell part at a target, let the rest run with a stop. Complete and tested: copy it whole, then change only `parameters`.

One symbol (stock, ETF, crypto, crypto perpetual or futures), long only. It buys when the
price is above its own average (`average_length` bars of `bar_size`). Right after the buy
fills, two orders rest at the broker: a limit order that sells `sell_fraction` of the
position `target_percent` above the entry, and a stop order `stop_percent` under the entry
for the whole position. When the target fills, the stop is replaced in the same moment by
one for exactly what is still held, so the stop can never sell more than the bot holds and
the rest is never without a stop. The rest has no profit target: only the stop closes it.
After a position is closed the bot buys again at the next check that finds the price
above the average.

Size: `account_fraction` of the account per entry; `quantity` sets a fixed number of
shares, coins or contracts instead. Perpetuals are margined in USDT (the backtest wallet
is USDT), with no leverage unless the person asks.

Limits: a gap through the stop loses more than `stop_percent`; selling part at the target
cuts the winners as well as the risk; the entry is checked once per bar, while the target
and the stop rest at the broker and fill between checks; stocks trade whole shares and
futures whole contracts, so one contract cannot be split (set `quantity` to 2 or more).
"""
import math

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

SLEEPTIME = {"day": "1D", "hour": "60M", "30 minutes": "30M", "15 minutes": "15M",
             "5 minutes": "5M", "minute": "1M"}
HISTORY = {"hour": "60 minutes"}  # every other bar size is asked for by its own name


class ScaleOutRunner(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # "stock" (also ETFs), "crypto", "crypto_future" (perpetual), "cont_future"
        "bar_size": "hour",  # "day", "hour", "15 minutes", "5 minutes", "minute"
        "average_length": 50,  # buy when the price is above the average of this many bars
        "account_fraction": 0.95,  # share of the account per entry
        "quantity": None,  # fixed shares, coins or contracts instead of account_fraction
        "target_percent": 5.0,  # the part is sold this far above the entry (5.0 = 5 percent)
        "sell_fraction": 0.5,  # share of the position sold at the target (0.5 = half)
        "stop_percent": 3.0,  # stop this far under the entry, for whatever is still held
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        kind = p["asset_type"]
        self.sleeptime = SLEEPTIME.get(p["bar_size"], "1D")
        self.vars.quote = None
        if kind == "crypto_future":
            self.set_market("24/7")
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CRYPTO_FUTURE)
        elif kind == "crypto":
            self.set_market("24/7")
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CRYPTO)
            self.vars.quote = Asset("USD", asset_type=Asset.AssetType.FOREX)
        elif kind == "cont_future":
            self.set_market("us_futures")
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CONT_FUTURE)
        else:
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.STOCK)
        self.vars.stop_price = None

    def _working(self) -> list:
        return [o for o in self.get_orders() if o.asset == self.vars.asset and o.is_active()]

    def _round(self, units: float) -> float:
        kind = self.get_parameters()["asset_type"]
        if kind in ("crypto", "crypto_future"):
            return math.floor(units * 1000) / 1000
        return float(math.floor(units))  # whole shares, whole contracts

    def _entry_quantity(self, price: float) -> float:
        p = self.get_parameters()
        if p["quantity"] is not None:
            return float(p["quantity"])
        if p["asset_type"] == "cont_future":
            return 2.0  # two contracts so one can be sold at the target
        return self._round(float(self.get_portfolio_value()) * float(p["account_fraction"]) / price)

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        length = int(p["average_length"])
        bars = self.get_historical_prices(asset, length + 5, HISTORY.get(p["bar_size"], p["bar_size"]))
        if bars is None or bars.df is None or len(bars.df) < length:
            return  # warming up
        average = float(bars.df["close"].iloc[-length:].mean())
        price = self.get_last_price(asset, quote=self.vars.quote)
        if not price:
            return
        price = float(price)
        last = bars.df.iloc[-1]
        self.add_ohlc(p["symbol"], open=float(last["open"]), high=float(last["high"]), low=float(last["low"]),
                      close=float(last["close"]), dt=last.name, asset=asset)
        self.add_line(f"Average {length}", average, color="orange", asset=asset)
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        if held > 0:
            return  # the target and the stop rest at the broker
        for order in self._working():
            self.cancel_order(order)  # flat: no stop or target may stay working
        if price <= average or self._working():
            return  # under the average, or an order is still working
        quantity = self._entry_quantity(price)
        if quantity > 0:
            self.submit_order(self.create_order(asset, quantity, "buy", quote=self.vars.quote))
            self.add_marker("Buy", price, color="green", symbol="arrow-up", asset=asset)

    def on_filled_order(self, position, order, price, quantity, multiplier) -> None:  # type: ignore[no-untyped-def]
        p, asset = self.get_parameters(), self.vars.asset
        if order.asset != asset:
            return
        if order.side == "buy":
            entry = float(price)
            self.vars.stop_price = round(entry * (1 - float(p["stop_percent"]) / 100), 2)
            part = self._round(float(quantity) * float(p["sell_fraction"]))
            if part > 0:
                target = round(entry * (1 + float(p["target_percent"]) / 100), 2)
                self.submit_order(self.create_order(asset, part, "sell", limit_price=target, quote=self.vars.quote))
            self.submit_order(self.create_order(asset, quantity, "sell", stop_price=self.vars.stop_price, quote=self.vars.quote))
        elif order.stop_price is not None:
            for other in self._working():
                self.cancel_order(other)  # the stop closed everything that was left
        else:
            # The part was sold at the target: the stop must now cover only what is left.
            for other in self._working():
                if other.stop_price is not None:
                    self.cancel_order(other)
            left = self.get_position(asset)
            remaining = abs(float(left.quantity)) if left else 0.0
            if remaining > 0:
                self.submit_order(self.create_order(asset, remaining, "sell", stop_price=self.vars.stop_price, quote=self.vars.quote))


if __name__ == "__main__":
    if IS_BACKTESTING:
        kind = ScaleOutRunner.parameters["asset_type"]
        extra: dict = {}
        if kind == "crypto_future":
            fee = TradingFee(percent_fee=0.0005)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee], "benchmark_asset": None,
                     "quote_asset": Asset("USDT", asset_type=Asset.AssetType.CRYPTO)}
        elif kind == "crypto":
            fee = TradingFee(percent_fee=0.001)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee], "benchmark_asset": None,
                     "quote_asset": Asset("USD", asset_type=Asset.AssetType.FOREX)}
        elif kind == "cont_future":
            fee = TradingFee(per_contract_fee=0.50)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee], "benchmark_asset": None}
        else:
            extra = {"benchmark_asset": "SPY"}
        ScaleOutRunner.backtest(datasource_class=None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        if ScaleOutRunner.parameters["asset_type"] == "crypto_future":
            trader.add_strategy(ScaleOutRunner(quote_asset=Asset("USDT", asset_type=Asset.AssetType.CRYPTO)))
        else:
            trader.add_strategy(ScaleOutRunner())
        trader.run_all()
