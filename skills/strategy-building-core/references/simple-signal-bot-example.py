"""Simple signal bot: one asset, cross in / cross out, market orders. Copy and adapt.

LumiBot tracks submitted orders and fills. Ask for native bar sizes ("15 minutes")
instead of resampling minute bars. A stop or target is ONE bracket order resting
at the broker when the entry is sent (live bots sleep between iterations).
"""
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class SignalBot(Strategy):
    parameters = {"symbol": "MNQ", "bar_size": "15 minutes", "fast": 9, "slow": 21,
                  "quantity": 1, "stop_pct": None, "target_pct": None}
    # quantity is futures contracts. For stocks, ETFs or crypto with no size named,
    # buy with most of the cash (e.g. 95% of cash / price), never a single share,
    # and say the size in the reply.

    def initialize(self) -> None:
        self.sleeptime = "15M"  # match the bar size
        self.vars.asset = Asset(self.parameters["symbol"], asset_type=Asset.AssetType.CONT_FUTURE)
        self.vars.prev_diff = None

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        fast = self.indicators.ema(asset, length=p["fast"], timestep=p["bar_size"])
        slow = self.indicators.ema(asset, length=p["slow"], timestep=p["bar_size"])
        if fast is None or slow is None or fast != fast or slow != slow:
            return  # still warming up
        diff, prev = float(fast) - float(slow), self.vars.prev_diff
        self.vars.prev_diff = diff
        self.add_line("EMA fast", float(fast), asset=asset)
        self.add_line("EMA slow", float(slow), asset=asset)
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        if prev is None or (held <= 0 and any(o.is_active() for o in self.get_orders())):
            return  # warming up, or the entry order is still working
        price = self.get_last_price(asset)
        if prev <= 0 < diff and held <= 0:
            if p["stop_pct"] or p["target_pct"]:
                order = self.create_order(
                    asset, p["quantity"], "buy", order_class=Order.OrderClass.BRACKET,
                    secondary_stop_price=price * (1 - (p["stop_pct"] or 0.99)),
                    secondary_limit_price=price * (1 + (p["target_pct"] or 99)))
            else:
                order = self.create_order(asset, p["quantity"], "buy")
            self.submit_order(order)
        elif prev >= 0 > diff and held > 0:
            self.cancel_open_orders()  # drop the resting stop/target before the exit
            self.submit_order(self.create_order(asset, held, "sell"))


if __name__ == "__main__":
    if IS_BACKTESTING:
        SignalBot.backtest(datasource_class=None, benchmark_asset=None)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(SignalBot())
        trader.run_all()
