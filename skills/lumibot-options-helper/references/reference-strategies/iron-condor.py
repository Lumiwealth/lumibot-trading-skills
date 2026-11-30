from datetime import timedelta

from lumibot.components.options_helper import OptionsHelper
from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy
from lumibot.traders import Trader


class BotSpotStrategy(Strategy):
    # SPY iron condor. Enters at 10:00 on the nearest expiry at least 1 day out.
    # Shorts about 0.16 delta, wings 5 points. Exit at 50% of credit, a loss of
    # 2x credit, or 15:45 on expiry day. One package at a time.
    parameters = {"symbol": "SPY", "short_delta": 0.16, "wing": 5.0,
                  "take_profit": 0.5, "stop_mult": 2.0}

    def initialize(self):
        self.sleeptime = "1M"
        self.oh = OptionsHelper(self)
        self.vars.pkg = None
        self.vars.last_entry_date = None
        self.vars.chains = None
        self.vars.chains_date = None

    # ---------- helpers ----------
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

    def _opt(self, und, expiry, strike, right):
        return Asset(und.symbol, asset_type="option", expiration=expiry,
                     strike=strike, right=right, underlying_asset=und)

    def _held(self):
        out = []
        for leg in self.vars.pkg["legs"]:
            pos = self.get_position(leg)
            if pos is not None and float(pos.quantity) != 0:
                out.append(pos)
        return out

    def _value(self, positions, use_fill):
        total = 0.0
        for p in positions:
            px = p.avg_fill_price if use_fill else self.get_last_price(p.asset)
            if px is None:
                return None
            total += float(p.quantity) * float(px) * 100
        return total

    def _close(self, positions, why):
        orders = [self.create_order(p.asset, int(abs(float(p.quantity))),
                                    "buy" if float(p.quantity) < 0 else "sell")
                  for p in positions]
        if orders and self.oh.execute_orders(orders):
            self.log_message(f"Closing condor: {why}")
            self.vars.pkg["status"] = "closing"

    # ---------- main loop ----------
    def on_trading_iteration(self):
        dt = self.get_datetime()
        today = dt.date()
        if self.vars.pkg is not None:
            self._manage(dt)
            return
        if (dt.hour, dt.minute) != (10, 0) or self.vars.last_entry_date == today:
            return
        self.vars.last_entry_date = today
        self._enter(today)

    def _enter(self, today):
        und = Asset(self.parameters["symbol"])
        spot = self.get_last_price(und)
        if spot is None:
            return
        chains = self._chains(und, today)
        if not chains:
            return
        expiry = self.oh.get_expiration_on_or_after_date(
            today + timedelta(days=1), chains, "call", underlying_asset=und)
        if expiry is None:
            return
        d = float(self.parameters["short_delta"])
        wing = float(self.parameters["wing"])
        sp = self.oh.find_strike_for_delta(underlying_asset=und, underlying_price=float(spot),
                                           target_delta=-d, expiry=expiry, right="put")
        sc = self.oh.find_strike_for_delta(underlying_asset=und, underlying_price=float(spot),
                                           target_delta=d, expiry=expiry, right="call")
        puts = self._listed(chains, expiry, "put")
        calls = self._listed(chains, expiry, "call")
        sp, sc = self._nearest(puts, sp), self._nearest(calls, sc)
        if sp is None or sc is None or (sp - wing) not in puts or (sc + wing) not in calls:
            self.log_message(f"No valid condor strikes for {expiry}: sp={sp} sc={sc}")
            return
        legs = [
            (self._opt(und, expiry, sp, "put"), "sell"),
            (self._opt(und, expiry, sp - wing, "put"), "buy"),
            (self._opt(und, expiry, sc, "call"), "sell"),
            (self._opt(und, expiry, sc + wing, "call"), "buy"),
        ]
        orders = [self.create_order(a, 1, side) for a, side in legs]
        if self.oh.execute_orders(orders):
            self.vars.pkg = {"legs": [a for a, _ in legs], "expiry": expiry, "opened": today,
                             "status": "entering", "entry": None}
            self.log_message(f"Condor submitted {expiry} P{sp - wing}/{sp} C{sc}/{sc + wing}")

    def _manage(self, dt):
        pkg = self.vars.pkg
        today = dt.date()
        held = self._held()
        if pkg["status"] == "entering":
            if len(held) == len(pkg["legs"]):
                pkg["entry"] = self._value(held, use_fill=True)
                pkg["status"] = "open"
            elif not held and today != pkg["opened"]:
                self.log_message("Condor entry never filled; cancelling")
                self.cancel_open_orders()
                self.vars.pkg = None
                return
            else:
                return
        if pkg["status"] == "closing" or not held:
            if not held:
                self.vars.pkg = None
            return
        mark = self._value(held, use_fill=False)
        entry = pkg["entry"]
        if mark is None or entry is None:
            return
        pnl = mark - entry
        credit = abs(entry)
        if credit > 0 and pnl >= float(self.parameters["take_profit"]) * credit:
            self._close(held, f"take profit pnl={pnl:.0f}")
        elif credit > 0 and pnl <= -float(self.parameters["stop_mult"]) * credit:
            self._close(held, f"stop pnl={pnl:.0f}")
        elif today >= pkg["expiry"] and (dt.hour, dt.minute) >= (15, 45):
            self._close(held, "expiry day 15:45")

    def before_market_closes(self):
        # Runs near every close, early ones included: a 1 PM session never reaches 15:45,
        # so an expiring condor is closed here instead of being held to expiry.
        pkg = self.vars.pkg
        if pkg and pkg["status"] == "open" and self.get_datetime().date() >= pkg["expiry"]:
            held = self._held()
            if held:
                self._close(held, "expiry day, market closing")


# BotSpot runtime owns this runner block. Keep it in the standard
# IS_BACKTESTING/live-Trader shape so BotSpot/LumiBot can inject backtest dates,
# budget, broker credentials, and runtime settings outside strategy code.
# Strategy authors should edit class behavior above, not this execution harness.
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
        strategy = BotSpotStrategy(
            quote_asset=quote_asset,
            parameters=params,
        )
        trader.add_strategy(strategy)
        trader.run_all()
