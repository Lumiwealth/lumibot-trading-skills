from datetime import timedelta

from lumibot.components.options_helper import OptionsHelper
from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy
from lumibot.traders import Trader


class BotSpotStrategy(Strategy):
    # Reference plain Python vertical spread, built for fast option backtests.
    # kind "put_credit": every Monday sell a ~0.20 delta put about 30 days out and
    #   buy the put `width` lower. kind "call_debit": buy a ~0.40 delta call and sell
    #   the call `width` higher. One spread at a time, 1 contract. Exit at
    #   take_profit of the credit (or debit), at stop_mult of the credit (credit
    #   spreads), or with exit_dte days left.
    parameters = {"symbol": "SPY", "kind": "put_credit", "delta": 0.20, "width": 5.0,
                  "min_dte": 30, "max_dte": 45, "take_profit": 0.5, "stop_mult": 2.0,
                  "exit_dte": 0, "entry_weekday": 0}

    def initialize(self):
        # A Monday entry plus price-based exits needs intraday checks. The entry
        # search still runs once per entry day; only held legs are priced.
        self.sleeptime = "5M"
        self.oh = OptionsHelper(self)
        self.vars.pkg = None             # set while a spread is entering, open or closing
        self.vars.last_entry_date = None  # one entry attempt per entry day, kept after exits

    def on_trading_iteration(self):
        dt = self.get_datetime()
        today = dt.date()
        und = Asset(self.parameters["symbol"])
        options_held = [p for p in self.get_positions()
                        if p.asset.asset_type == "option" and p.asset.symbol == und.symbol]
        working = [o for o in self.get_orders() if o.is_active()]
        if self.vars.pkg is not None and not options_held and not working:
            self.vars.pkg = None         # the legs are gone: the next entry day may enter
        if self.vars.pkg is not None or options_held or working:
            self._manage(dt, options_held)
            return
        if today.weekday() != int(self.parameters["entry_weekday"]) or dt.hour < 10:
            return
        if self.vars.last_entry_date == today:
            return
        self.vars.last_entry_date = today
        self._enter(und, today)

    def _enter(self, und, today):
        spot = self.get_last_price(und)
        chains = self.get_chains(und)    # once per entry day
        if spot is None or not chains:
            self.log_message("Skip entry: no price or chain")
            return
        credit = self.parameters["kind"] == "put_credit"
        right = "put" if credit else "call"
        expiry = self.oh.get_expiration_on_or_after_date(
            today + timedelta(days=int(self.parameters["min_dte"])), chains, right,
            underlying_asset=und)
        if expiry is None or (expiry - today).days > int(self.parameters["max_dte"]):
            self.log_message(f"Skip entry: no {right} expiry in the DTE window ({expiry})")
            return
        delta = float(self.parameters["delta"])
        strike = self.oh.find_strike_for_delta(
            underlying_asset=und, underlying_price=float(spot),
            target_delta=-delta if credit else delta, expiry=expiry, right=right,
            chains=chains)       # one delta search per entry
        if strike is None:
            self.log_message(f"Skip entry: no {right} strike near {delta} delta")
            return
        listed = sorted(float(s) for s in chains.strikes(expiry, right.upper()))
        width = float(self.parameters["width"])
        other = strike - width if credit else strike + width
        if strike not in listed or other not in listed:
            self.log_message(f"Skip entry: strikes {strike}/{other} not listed for {expiry}")
            return
        main_leg = Asset(und.symbol, asset_type="option", expiration=expiry, strike=strike,
                         right=right, underlying_asset=und)
        wing = Asset(und.symbol, asset_type="option", expiration=expiry, strike=other,
                     right=right, underlying_asset=und)
        orders = ([self.create_order(main_leg, 1, "sell"), self.create_order(wing, 1, "buy")]
                  if credit else
                  [self.create_order(main_leg, 1, "buy"), self.create_order(wing, 1, "sell")])
        if self.oh.execute_orders(orders):    # both legs as one package
            self.vars.pkg = {"legs": [main_leg, wing], "expiry": expiry, "entry": None,
                             "status": "entering"}
            self.log_message(f"Spread submitted {right} {strike}/{other} {expiry}")

    def _manage(self, dt, options_held):
        pkg = self.vars.pkg
        if pkg is None or pkg["status"] == "closing":
            return
        held = [p for p in options_held if p.asset in pkg["legs"]]
        if len(held) < len(pkg["legs"]):
            return                       # still filling, or partly closed: wait
        if pkg["entry"] is None:
            if any(p.avg_fill_price is None for p in held):
                return                   # fill prices not reported yet
            pkg["entry"] = sum(float(p.quantity) * float(p.avg_fill_price) * 100 for p in held)
            pkg["status"] = "open"
        marks = [self.get_last_price(p.asset) for p in held]   # held legs only
        if any(m is None for m in marks):
            return
        mark = sum(float(p.quantity) * float(m) * 100 for p, m in zip(held, marks))
        pnl = mark - pkg["entry"]
        basis = abs(pkg["entry"])
        days_left = (pkg["expiry"] - dt.date()).days
        why = None
        if basis and pnl >= float(self.parameters["take_profit"]) * basis:
            why = f"take profit pnl={pnl:.0f}"
        elif self.parameters["kind"] == "put_credit" and basis and pnl <= -float(self.parameters["stop_mult"]) * basis:
            why = f"stop pnl={pnl:.0f}"
        elif days_left <= int(self.parameters["exit_dte"]):
            why = f"{days_left} days left"
        if why:
            closing = [self.create_order(p.asset, int(abs(float(p.quantity))),
                                         "buy" if float(p.quantity) < 0 else "sell") for p in held]
            if self.oh.execute_orders(closing):   # close as one package
                pkg["status"] = "closing"
                self.log_message(f"Closing spread: {why}")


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
