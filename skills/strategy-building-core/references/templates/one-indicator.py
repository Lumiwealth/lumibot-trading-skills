# ruff: noqa: E501, RUF012
"""One-indicator bot. Complete and tested: copy it whole, then change only `parameters`.

One symbol (stock, ETF, futures or crypto), one indicator, long only.
- mode "cross": buy when the fast line crosses above the slow line, sell when it
  crosses back below (EMA or SMA).
- mode "threshold": buy when the indicator is below `enter_below` (or above
  `enter_above`), sell when it is above `exit_above` (or below `exit_below`).
- mode "above": hold while the price is above its own average (`indicator`
  with `length`), cash otherwise; "price above the 200-day average" is
  mode "above", length 200. `signal_symbol` reads the average from another
  symbol (QQQ signal, TQQQ held); leave it None for the traded symbol.
Bars come in the size asked for ("day", "hour", "15 minutes", "minute"); never
resample by hand. A stop or target is one bracket order resting at the broker.
Size: `allocation` is the share of the account per entry (stocks, ETFs, crypto);
futures trade `quantity` contracts (1 when not set). Set `quantity` for a fixed
number of shares or coins instead of `allocation`.

Limits: built-in LumiBot indicators only; never use this file when trading
signals or labels from a saved custom indicator created or pasted in the
conversation: attach that saved indicator via `indicators(action="attach")` and
read it with `self.indicators.get("<key>", asset, version=1)` instead.
"""
import math

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

SLEEPTIME = {"day": "1D", "hour": "1H", "30 minutes": "30M", "15 minutes": "15M",
             "5 minutes": "5M", "minute": "1M"}


class OneIndicatorBot(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # "stock" (also ETFs), "cont_future", "crypto"
        "bar_size": "day",  # "day", "hour", "15 minutes", "5 minutes", "minute"
        "mode": "cross",  # "cross" or "threshold"
        "indicator": "sma",  # cross: "ema" or "sma"; threshold: "rsi", "ema", "sma", ...
        "fast": 50, "slow": 200,  # cross lengths
        "length": 14,  # threshold / above indicator length
        "signal_symbol": None,  # above: symbol whose price and average decide
        "enter_below": None, "enter_above": None,  # threshold entry (set one)
        "exit_above": None, "exit_below": None,  # threshold exit (set one)
        "allocation": 0.95,  # share of the account per entry
        "quantity": None,  # fixed shares/coins/contracts
        "stop_pct": None, "target_pct": None,  # for example 0.02 = 2 percent
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.sleeptime = SLEEPTIME.get(p["bar_size"], "1D")
        if p["asset_type"] == "cont_future":
            self.set_market("us_futures")
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CONT_FUTURE)
        elif p["asset_type"] == "crypto":
            self.set_market("24/7")
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CRYPTO)
        else:
            self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.STOCK)
        self.vars.signal = (Asset(p["signal_symbol"], asset_type=Asset.AssetType.STOCK)
                            if p["signal_symbol"] else self.vars.asset)
        self.vars.prev_diff = None
        self.vars.exit_pending = False
        # Crypto trades against US dollars; other assets need no quote.
        self.vars.quote = (Asset("USD", asset_type=Asset.AssetType.FOREX)
                           if p["asset_type"] == "crypto" else None)

    def _value(self, name: str, length: int, asset: Asset | None = None) -> float | None:
        value = getattr(self.indicators, name)(
            asset or self.vars.asset, length=length, timestep=self.get_parameters()["bar_size"])
        if value is None or not math.isfinite(float(value)):
            return None  # warming up
        return float(value)

    def _signals(self) -> tuple[bool, bool] | None:
        """(enter, exit) for this bar, or None while warming up."""
        p = self.get_parameters()
        if p["mode"] == "cross":
            fast, slow = self._value(p["indicator"], p["fast"]), self._value(p["indicator"], p["slow"])
            if fast is None or slow is None:
                return None
            self.add_line(f"{p['indicator'].upper()} {p['fast']}", fast, color="blue", asset=self.vars.asset)
            self.add_line(f"{p['indicator'].upper()} {p['slow']}", slow, color="orange", asset=self.vars.asset)
            diff, prev = fast - slow, self.vars.prev_diff
            self.vars.prev_diff = diff
            if prev is None:
                return None
            return prev <= 0 < diff, prev >= 0 > diff
        if p["mode"] == "above":
            avg = self._value(p["indicator"], p["length"], self.vars.signal)
            price = self.get_last_price(self.vars.signal)
            if avg is None or not price:
                return None
            self.add_line(f"{p['indicator'].upper()} {p['length']}", avg, color="orange", asset=self.vars.signal)
            return float(price) > avg, float(price) <= avg
        value = self._value(p["indicator"], p["length"])
        if value is None:
            return None
        self.add_line(f"{p['indicator'].upper()} {p['length']}", value, color="blue",
                      asset=self.vars.asset, plot_name="indicator")
        enter = ((p["enter_below"] is not None and value < p["enter_below"])
                 or (p["enter_above"] is not None and value > p["enter_above"]))
        leave = ((p["exit_above"] is not None and value > p["exit_above"])
                 or (p["exit_below"] is not None and value < p["exit_below"]))
        return enter, leave

    def _entry_quantity(self, price: float) -> float:
        p = self.get_parameters()
        if p["quantity"] is not None:
            return float(p["quantity"])
        if p["asset_type"] == "cont_future":
            return 1.0  # one contract unless the person names a number
        budget = min(float(self.cash), float(self.portfolio_value) * float(p["allocation"]))
        units = budget / (price * 1.005)  # small allowance so the fill fits the cash
        return math.floor(units * 1000) / 1000 if p["asset_type"] == "crypto" else float(math.floor(units))

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        signals = self._signals()
        if signals is None:
            return
        enter, leave = signals
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        working = [o for o in self.get_orders() if o.asset == asset and o.is_active()]
        if held <= 0:
            self.vars.exit_pending = False
        if held > 0 and self.vars.exit_pending:
            return  # the exit order is still working
        if held > 0 and leave:
            if working:
                self.cancel_open_orders(working)  # drop only this symbol's resting stop or target
            self.submit_order(self.create_order(asset, held, "sell", quote=self.vars.quote))
            self.vars.exit_pending = True
            self.add_marker("Sell", self.get_last_price(asset, quote=self.vars.quote), color="red", symbol="arrow-down", asset=asset)
        elif held <= 0 and enter and not working:  # never buy again while bought or pending
            price = self.get_last_price(asset, quote=self.vars.quote)
            if not price or price <= 0:
                return
            quantity = self._entry_quantity(float(price))
            if quantity <= 0:
                return
            if p["stop_pct"] or p["target_pct"]:
                entry_order = self.create_order(
                    asset, quantity, "buy", quote=self.vars.quote, order_class=Order.OrderClass.BRACKET,
                    secondary_stop_price=float(price) * (1 - p["stop_pct"]) if p["stop_pct"] else None,
                    secondary_limit_price=float(price) * (1 + p["target_pct"]) if p["target_pct"] else None)
            else:
                entry_order = self.create_order(asset, quantity, "buy", quote=self.vars.quote)
            self.submit_order(entry_order)
            self.add_marker("Buy", float(price), color="green", symbol="arrow-up", asset=asset)


if __name__ == "__main__":
    if IS_BACKTESTING:
        kind = OneIndicatorBot.parameters["asset_type"]
        extra = {}
        if kind == "cont_future":
            fee = TradingFee(per_contract_fee=0.50)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee]}
        elif kind == "crypto":
            fee = TradingFee(percent_fee=0.001)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee],
                     "quote_asset": Asset("USD", asset_type=Asset.AssetType.FOREX)}
        OneIndicatorBot.backtest(datasource_class=None,
                       benchmark_asset="SPY" if kind == "stock" else None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(OneIndicatorBot())
        trader.run_all()
