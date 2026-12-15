# ruff: noqa: E501, RUF012
"""The wheel on one stock. Complete and tested: copy it whole, then change only `parameters`.

Once a day: if the account holds 100 or more shares (for example after a put was
assigned), sell one covered call for every 100 shares not already covered, at the
strike nearest `call_delta`. Otherwise, when no put is open, sell cash-secured puts at
the strike nearest `put_delta`, in the expiry closest to `target_days` out (at least 7
days), only as many as the cash fully covers at the strike and at most `max_puts`.
Calls are only ever sold against shares and puts only against cash: nothing is naked.

`take_profit` (None, or 0.5 = when it has made half of what was received) buys a short
option back early; the next one is sold on the next daily check. With None they are held
to expiry: an expired put leaves cash (sell the next put), an assigned put leaves shares
(sell calls on them), and assigned calls take the shares away (back to puts).

Index symbols (SPX, NDX, RUT, XSP and their weeklies) settle in cash: an assigned index put
pays the difference in cash and no shares ever arrive, so on an index this bot only sells
cash-secured puts. Tell the customer that before building it.

Limits: one check a day at the open, so a take profit can fill a little past the level;
strikes come from the delta the data gives on the day; the shares themselves are never
sold by the bot, only called away; options need the customer's own Alpaca or Polygon data;
a new put is sold on any day none is open (no weekday setting) and covered calls are sold
after an assignment, so for only a put on a set day save option-legs-example.py with one put leg.
"""
from datetime import date, datetime, timedelta

from lumibot.components.options_helper import OptionsHelper  # type: ignore[import-not-found]
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, Order  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


CASH_SETTLED = {"SPX", "SPXW", "NDX", "NDXP", "RUT", "RUTW", "XSP", "DJX", "OEX", "XEO", "VIX"}


class Wheel(Strategy):
    parameters = {
        "symbol": "SPY",
        "put_delta": 0.30,  # strike of the put sold: delta nearest this (0.20 is further below the price, safer)
        "call_delta": 0.30,  # strike of the covered call sold: delta nearest this
        "target_days": 30,  # expiry closest to this many days out (never under 7)
        "max_puts": 1,  # at most this many puts at once (also capped by the cash)
        "take_profit": None,  # None, or buy a short option back when it has made this share of its credit (0.5 = half)
    }

    def initialize(self) -> None:
        self.sleeptime = "1D"
        self.options_helper = OptionsHelper(self)
        self.vars.credits = {}  # option key -> credit received per contract

    @staticmethod
    def _as_date(value: object) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()

    @staticmethod
    def _key(asset: Asset) -> str:
        return f"{asset.right}:{asset.strike}:{asset.expiration}"

    def _holdings(self) -> tuple[float, list, list]:
        symbol = self.get_parameters()["symbol"]
        shares = 0.0
        short_calls: list = []
        short_puts: list = []
        for position in self.get_positions():
            asset = position.asset
            if asset.symbol != symbol:
                continue
            kind = str(getattr(asset.asset_type, "value", asset.asset_type)).lower()
            qty = float(position.quantity)
            if kind == "stock":
                shares += qty
            elif kind == "option" and qty < 0:
                right = str(getattr(asset, "right", "") or "").lower()
                (short_calls if right == "call" else short_puts).append((asset, -qty))
        return shares, short_calls, short_puts

    def _take_profits(self, shorts: list) -> bool:
        """Buy back short options that made `take_profit` of their credit; True if any order went out."""
        target = self.get_parameters()["take_profit"]
        underlying = self._underlying()
        sent = False
        for asset, qty in shorts:
            credit = self.vars.credits.get(self._key(asset))
            price = self.get_last_price(asset)
            if not target or not credit or price is None:
                continue
            if float(price) <= credit * (1 - target):
                self.submit_order(self.create_order(asset, qty, Order.OrderSide.BUY_TO_CLOSE))
                spot = self.get_last_price(underlying)
                if spot:
                    self.add_marker("Take Profit", float(spot), color="blue", symbol="star",
                                    detail_text=f"Bought back {asset.right} {asset.strike:g} ({1 - float(price) / credit:.0%} profit)",
                                    asset=underlying)
                self.log_message(f"Bought back {asset.right} {asset.strike}: made {1 - float(price) / credit:.0%} of the credit")
                sent = True
        return sent

    def _underlying(self) -> Asset:
        symbol = self.get_parameters()["symbol"]
        return Asset(symbol, asset_type="index") if symbol.upper() in CASH_SETTLED else Asset(symbol)

    def _pick(self, right: str, price: float) -> Asset | None:
        p = self.get_parameters()
        underlying = self._underlying()
        chains = self.get_chains(underlying)
        if not chains:
            return None
        today = self.get_datetime().date()
        target = today + timedelta(days=p["target_days"])
        table = chains["Chains"][right.upper()]
        expiries = [e for e in (self._as_date(k) for k in table) if (e - today).days >= 7]
        if not expiries:
            return None
        expiry = min(expiries, key=lambda e: abs((e - target).days))
        wanted = abs(float(p["call_delta"] if right == "call" else p["put_delta"]))
        target_delta = wanted if right == "call" else -wanted
        best = self.options_helper.find_strike_for_delta(
            underlying_asset=underlying,
            underlying_price=float(price),
            target_delta=target_delta,
            expiry=expiry,
            right=right,
            chains=chains,
        )
        if best is None:
            return None
        return Asset(p["symbol"], asset_type="option", expiration=expiry, strike=float(best), right=right)

    def _sell(self, option: Asset, contracts: int) -> None:
        price = self.get_last_price(option)
        if price:
            self.vars.credits[self._key(option)] = float(price)
        self.submit_order(self.create_order(option, contracts, Order.OrderSide.SELL_TO_OPEN))

    def on_trading_iteration(self) -> None:
        p = self.get_parameters()
        if any(o.is_active() for o in self.get_orders()):
            return  # wait for the last order to settle
        underlying = self._underlying()
        shares, short_calls, short_puts = self._holdings()
        if short_puts:
            self.add_line("Short Put Strike", float(short_puts[0][0].strike), color="green", style="dashed",
                          detail_text=f"Short put {short_puts[0][0].strike:g}", asset=underlying)
        if short_calls:
            self.add_line("Short Call Strike", float(short_calls[0][0].strike), color="orange", style="dashed",
                          detail_text=f"Short call {short_calls[0][0].strike:g}", asset=underlying)
        if self._take_profits(short_calls + short_puts):
            return
        price = self.get_last_price(underlying)
        if not price:
            return
        if shares >= 100:
            contracts = int(shares // 100) - int(sum(q for _, q in short_calls))
            if contracts > 0:
                call = self._pick("call", price)
                if call is not None:
                    self._sell(call, contracts)
                    self.add_line("Short Call Strike", float(call.strike), color="orange", style="dashed",
                                  detail_text=f"Covered call {call.strike:g}", asset=underlying)
                    self.add_marker("Sell Call", float(price), color="orange", symbol="arrow-down",
                                    detail_text=f"Sold {contracts} call(s) @ {call.strike:g} exp {call.expiration}",
                                    asset=underlying)
                    self.log_message(f"Sold {contracts} covered call(s) at {call.strike}, expiring {call.expiration}")
            return
        if short_puts:
            return
        put = self._pick("put", price)
        if put is None:
            return
        contracts = min(int(self.get_cash() // (put.strike * 100)), p["max_puts"])
        if contracts <= 0:
            self.log_message("Skipped: not enough cash to secure one put")
            return
        self._sell(put, contracts)
        self.add_line("Short Put Strike", float(put.strike), color="green", style="dashed",
                      detail_text=f"Cash-secured put {put.strike:g}", asset=underlying)
        self.add_marker("Sell Put", float(price), color="green", symbol="arrow-up",
                        detail_text=f"Sold {contracts} put(s) @ {put.strike:g} exp {put.expiration}",
                        asset=underlying)
        self.log_message(f"Sold {contracts} cash-secured put(s) at {put.strike}, expiring {put.expiration}")


if __name__ == "__main__":
    if IS_BACKTESTING:
        Wheel.backtest(datasource_class=None, benchmark_asset=Wheel.parameters["symbol"])
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(Wheel())
        trader.run_all()
