from datetime import timedelta

from lumibot.components.options_helper import OptionsHelper
from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy
from lumibot.traders import Trader


class BotSpotStrategy(Strategy):
    # Reference plain Python call butterfly, built for fast option backtests.
    # Every Friday at 14:00, if none is open, buy 1 lower call, sell 2 middle calls
    # and buy 1 upper call expiring the next Friday, centered on the listed strike
    # closest to the price, wings `wing` wide. Exit at take_profit of the debit or
    # on the day before expiry at 15:00.
    parameters = {"symbol": "SPY", "wing": 5.0, "take_profit": 1.0}

    def initialize(self):
        self.sleeptime = "5M"  # a 14:00 entry and price exits need intraday checks
        self.oh = OptionsHelper(self)
        self.vars.pkg = None
        self.vars.last_entry_date = None

    def on_trading_iteration(self):
        dt = self.get_datetime()
        today = dt.date()
        und = Asset(self.parameters["symbol"])
        options_held = [p for p in self.get_positions()
                        if p.asset.asset_type == "option" and p.asset.symbol == und.symbol]
        working = [o for o in self.get_orders() if o.is_active()]
        if self.vars.pkg is not None and not options_held and not working:
            self.vars.pkg = None
        if self.vars.pkg is not None or options_held or working:
            self._manage(dt, options_held)
            return
        if today.weekday() != 4 or (dt.hour, dt.minute) < (14, 0):
            return
        if self.vars.last_entry_date == today:
            return
        self.vars.last_entry_date = today
        self._enter(und, today)

    def _enter(self, und, today):
        spot = self.get_last_price(und)
        chains = self.get_chains(und)
        if spot is None or not chains:
            return
        expiry = self.oh.get_expiration_on_or_after_date(
            today + timedelta(days=7), chains, "call", underlying_asset=und)
        if expiry is None:
            return
        listed = sorted(float(s) for s in chains.strikes(expiry, "CALL"))
        if not listed:
            return
        middle = min(listed, key=lambda s: abs(s - float(spot)))  # no per-strike pricing
        wing = float(self.parameters["wing"])
        if middle - wing not in listed or middle + wing not in listed:
            self.log_message(f"Skip entry: wings not listed around {middle}")
            return
        def call(strike):
            return Asset(und.symbol, asset_type="option", expiration=expiry, strike=strike,
                         right="call", underlying_asset=und)
        orders = self.oh.build_butterfly_spread_orders(und, expiry, middle - wing, middle,
                                                       middle + wing, 1, "call")
        if orders and self.oh.execute_orders(orders):
            self.vars.pkg = {"legs": [call(middle - wing), call(middle), call(middle + wing)],
                             "expiry": expiry, "entry": None, "status": "entering"}
            self.log_message(f"Butterfly submitted {middle - wing}/{middle}/{middle + wing} {expiry}")

    def _manage(self, dt, options_held):
        pkg = self.vars.pkg
        if pkg is None or pkg["status"] == "closing":
            return
        held = [p for p in options_held if p.asset in pkg["legs"]]
        if len(held) < len(pkg["legs"]):
            return
        if pkg["entry"] is None:
            if any(p.avg_fill_price is None for p in held):
                return
            pkg["entry"] = sum(float(p.quantity) * float(p.avg_fill_price) * 100 for p in held)
            pkg["status"] = "open"
        marks = [self.get_last_price(p.asset) for p in held]  # held legs only
        if any(m is None for m in marks):
            return
        mark = sum(float(p.quantity) * float(m) * 100 for p, m in zip(held, marks))
        debit = abs(pkg["entry"])
        last_day = pkg["expiry"] - timedelta(days=1)
        why = None
        if debit and mark - pkg["entry"] >= float(self.parameters["take_profit"]) * debit:
            why = "take profit"
        elif dt.date() >= last_day and (dt.hour, dt.minute) >= (15, 0):
            why = "day before expiry 15:00"
        if why:
            closing = [self.create_order(p.asset, int(abs(float(p.quantity))),
                                         "buy" if float(p.quantity) < 0 else "sell") for p in held]
            if self.oh.execute_orders(closing):
                pkg["status"] = "closing"
                self.log_message(f"Closing butterfly: {why}")

    def before_market_closes(self):
        # Runs near every close, early ones included: a 1 PM session never reaches 15:00.
        pkg = self.vars.pkg
        if not pkg or pkg["status"] != "open":
            return
        if self.get_datetime().date() >= pkg["expiry"] - timedelta(days=1):
            held = [p for p in self.get_positions() if p.asset in pkg["legs"]]
            closing = [self.create_order(p.asset, int(abs(float(p.quantity))),
                                         "buy" if float(p.quantity) < 0 else "sell") for p in held]
            if closing and self.oh.execute_orders(closing):
                pkg["status"] = "closing"
                self.log_message("Closing butterfly: market closing before expiry")


# BotSpot runtime owns this runner block. Keep it in the standard
# IS_BACKTESTING/live-Trader shape so BotSpot/LumiBot can inject backtest dates,
# budget, broker credentials, and runtime settings outside strategy code.
if __name__ == "__main__":
    quote_asset = Asset("USD", Asset.AssetType.FOREX)
    params = BotSpotStrategy.parameters
    if IS_BACKTESTING:
        trading_fee = TradingFee(per_contract_fee=0.04)
        BotSpotStrategy.backtest(
            datasource_class=None,
            benchmark_asset=Asset("SPY", Asset.AssetType.STOCK),
            buy_trading_fees=[trading_fee],
            sell_trading_fees=[trading_fee],
            quote_asset=quote_asset,
            parameters=params,
        )
    else:
        trader = Trader()
        strategy = BotSpotStrategy(quote_asset=quote_asset, parameters=params)
        trader.add_strategy(strategy)
        trader.run_all()
