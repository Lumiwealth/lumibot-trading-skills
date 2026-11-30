from datetime import timedelta

from lumibot.components.options_helper import OptionsHelper
from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy
from lumibot.traders import Trader


class BotSpotStrategy(Strategy):
    # SPY wheel. With no shares: sell a cash-secured put about 0.30 delta,
    # 30 to 45 days out. If assigned (holding 100+ shares): sell covered calls
    # about 0.30 delta, 30 to 45 days out. Options are held to expiry; the next
    # leg is sold on the first daily check after the previous one expires.
    parameters = {"symbol": "SPY", "put_delta": 0.30, "call_delta": 0.30,
                  "min_dte": 30, "max_dte": 45}

    def initialize(self):
        self.sleeptime = "1D"
        self.oh = OptionsHelper(self)
        self.vars.chains = None
        self.vars.chains_date = None

    def _chains(self, und, today):
        if self.vars.chains is None or self.vars.chains_date != today:
            self.vars.chains = self.get_chains(und)
            self.vars.chains_date = today
        return self.vars.chains

    def _listed(self, chains, expiry, right):
        try:
            return sorted(float(s) for s in chains.strikes(expiry, right.upper()))
        except Exception:
            return []

    def _nearest(self, strikes, target):
        if not strikes or target is None:
            return None
        return min(strikes, key=lambda s: (abs(s - float(target)), s))

    def on_trading_iteration(self):
        today = self.get_datetime().date()
        sym = self.parameters["symbol"]
        und = Asset(sym)
        shares = 0
        short_opts = []
        for p in self.get_positions():
            a = p.asset
            if a.asset_type == "stock" and a.symbol == sym:
                shares = int(float(p.quantity))
            elif a.asset_type == "option" and float(p.quantity) < 0:
                short_opts.append(p)
        if short_opts:
            return  # wait for the open short option to expire or be assigned
        if any(o.asset.asset_type == "option" for o in self.get_orders()
               if o.is_active()):
            return  # an option order is still working

        spot = self.get_last_price(und)
        if spot is None:
            return
        chains = self._chains(und, today)
        if not chains:
            return
        right = "call" if shares >= 100 else "put"
        expiry = self.oh.get_expiration_on_or_after_date(
            today + timedelta(days=int(self.parameters["min_dte"])), chains, right,
            underlying_asset=und)
        if expiry is None or (expiry - today).days > int(self.parameters["max_dte"]):
            self.log_message(f"No {right} expiry in DTE window (got {expiry})")
            return
        if right == "call":
            target = float(self.parameters["call_delta"])
        else:
            target = -float(self.parameters["put_delta"])
        strike = self.oh.find_strike_for_delta(underlying_asset=und,
                                               underlying_price=float(spot),
                                               target_delta=target, expiry=expiry, right=right)
        strike = self._nearest(self._listed(chains, expiry, right), strike)
        if strike is None:
            self.log_message(f"No {right} strike near {target} delta for {expiry}")
            return
        if right == "call":
            qty = shares // 100
        else:
            qty = int(float(self.get_cash()) // (strike * 100))
        if qty < 1:
            self.log_message(f"Not enough cash/shares to sell a {right}")
            return
        opt = Asset(sym, asset_type="option", expiration=expiry, strike=strike,
                    right=right, underlying_asset=und)
        self.submit_order(self.create_order(opt, qty, "sell"))
        self.log_message(f"Wheel: sell {qty} {sym} {expiry} {strike} {right}")


# BotSpot runtime owns this runner block. Keep it in the standard
# IS_BACKTESTING/live-Trader shape so BotSpot/LumiBot can inject backtest dates,
# budget, broker credentials, and runtime settings outside strategy code.
# Strategy authors should edit class behavior above, not this execution harness.
if __name__ == "__main__":
    quote_asset = Asset("USD", Asset.AssetType.FOREX)
    params = BotSpotStrategy.parameters

    if IS_BACKTESTING:
        trading_fee = TradingFee(percent_fee=0.001)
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
        strategy = BotSpotStrategy(
            quote_asset=quote_asset,
            parameters=params,
        )
        trader.add_strategy(strategy)
        trader.run_all()
