# ruff: noqa: E501, RUF012
"""RSI dip buyer. Complete and tested: copy it whole, then change only `parameters`.

One symbol, long only: buy when a short RSI drops below `buy_below`, sell when it
rises above `sell_above`. It never buys again while it is already holding.
An optional stop or target is one bracket order resting at the broker.
Size: `allocation` is the share of the account per entry; futures trade
`quantity` contracts (1 when not set).
"""
import math

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

SLEEPTIME = {"day": "1D", "hour": "1H", "30 minutes": "30M", "15 minutes": "15M",
             "5 minutes": "5M", "minute": "1M"}
ASSET_TYPES = {"stock": Asset.AssetType.STOCK, "cont_future": Asset.AssetType.CONT_FUTURE,
               "crypto": Asset.AssetType.CRYPTO}


class RsiDipBuyer(Strategy):
    parameters = {
        "symbol": "SPY",
        "asset_type": "stock",  # "stock" (also ETFs), "cont_future", "crypto"
        "bar_size": "day",  # "day", "hour", "15 minutes", "5 minutes", "minute"
        "rsi_length": 2,
        "buy_below": 10,
        "sell_above": 60,
        "allocation": 0.95,  # share of the account per entry
        "quantity": None,  # fixed shares, coins or contracts instead of allocation
        "stop_pct": None, "target_pct": None,  # for example 0.05 = 5 percent
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.sleeptime = SLEEPTIME.get(p["bar_size"], "1D")
        if p["asset_type"] == "cont_future":
            self.set_market("us_futures")
        elif p["asset_type"] == "crypto":
            self.set_market("24/7")
        self.vars.asset = Asset(p["symbol"], asset_type=ASSET_TYPES[p["asset_type"]])
        self.vars.exit_pending = False
        # Crypto trades against US dollars; other assets need no quote.
        self.vars.quote = (Asset("USD", asset_type=Asset.AssetType.FOREX)
                           if p["asset_type"] == "crypto" else None)

    def _entry_quantity(self, price: float) -> float:
        p = self.get_parameters()
        if p["quantity"] is not None:
            return float(p["quantity"])
        if p["asset_type"] == "cont_future":
            return 1.0
        budget = min(float(self.cash), float(self.portfolio_value) * float(p["allocation"]))
        units = budget / (price * 1.005)  # small allowance so the fill fits the cash
        return math.floor(units * 1000) / 1000 if p["asset_type"] == "crypto" else float(math.floor(units))

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        rsi = self.indicators.rsi(asset, length=p["rsi_length"], timestep=p["bar_size"])
        if rsi is None or not math.isfinite(float(rsi)):
            return  # still warming up
        rsi = float(rsi)
        self.add_line(f"RSI {p['rsi_length']}", rsi, color="purple", asset=asset, plot_name="rsi")
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        working = [o for o in self.get_orders() if o.asset == asset and o.is_active()]
        if held <= 0:
            self.vars.exit_pending = False
        if held > 0 and self.vars.exit_pending:
            return  # the exit order is still working
        if held > 0 and rsi > p["sell_above"]:
            self.cancel_open_orders()  # drop a resting stop or target first
            self.submit_order(self.create_order(asset, held, "sell", quote=self.vars.quote))
            self.vars.exit_pending = True
            self.add_marker("Sell", self.get_last_price(asset, quote=self.vars.quote), color="red", symbol="arrow-down", asset=asset)
        elif held <= 0 and rsi < p["buy_below"] and not working:
            price = self.get_last_price(asset, quote=self.vars.quote)
            if not price or price <= 0:
                return
            quantity = self._entry_quantity(float(price))
            if quantity <= 0:
                return
            if p["stop_pct"] or p["target_pct"]:
                order = self.create_order(
                    asset, quantity, "buy", quote=self.vars.quote, order_class=Order.OrderClass.BRACKET,
                    secondary_stop_price=float(price) * (1 - p["stop_pct"]) if p["stop_pct"] else None,
                    secondary_limit_price=float(price) * (1 + p["target_pct"]) if p["target_pct"] else None)
            else:
                order = self.create_order(asset, quantity, "buy", quote=self.vars.quote)
            self.submit_order(order)
            self.add_marker("Buy", float(price), color="green", symbol="arrow-up", asset=asset)


if __name__ == "__main__":
    if IS_BACKTESTING:
        kind = RsiDipBuyer.parameters["asset_type"]
        extra = {}
        if kind == "cont_future":
            fee = TradingFee(per_contract_fee=0.50)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee]}
        elif kind == "crypto":
            fee = TradingFee(percent_fee=0.001)
            extra = {"buy_trading_fees": [fee], "sell_trading_fees": [fee],
                     "quote_asset": Asset("USD", asset_type=Asset.AssetType.FOREX)}
        RsiDipBuyer.backtest(datasource_class=None,
                       benchmark_asset="SPY" if kind == "stock" else None, **extra)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(RsiDipBuyer())
        trader.run_all()
