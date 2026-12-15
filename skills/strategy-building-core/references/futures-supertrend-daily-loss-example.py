# ruff: noqa: E501, RUF012
"""Futures on intraday bars with Supertrend, long and short, and a daily loss stop. Complete and tested: copy it whole, change only `parameters`.

Direction: Supertrend green means long, red means short (`allow_short` False = flat instead).
Hours: trades the whole futures session, evenings included. It is flat from `flat_from`
to `flat_to` (New York time, default 4 PM to 6 PM, the daily exchange break), so nothing
is held over the break or the weekend. A trading day starts at `flat_to`.
Size: `contracts` if set, else the account balance at the start of the trading day divided by
`dollars_per_contract`, rounded down, at least 1. It is fixed for the whole day, so a small dip never changes it.
Daily loss stop: when the day's loss reaches `daily_loss_dollars` the bot closes the
position and takes no new trade until the next trading day.

Rule notes: the daily loss stop is checked each minute, so a day can end beyond the dollar amount by one bar's move; that is how the rule works, not a breach of it. A reversal closes the held contract first and opens the new side one minute later. The futures week opens on Sunday at 6 PM New York time, so fills on Sunday evening are inside the session, not trades over the weekend; the bot is flat only from Friday 4 PM to Sunday 6 PM and during the 4 to 6 PM break. Every day the stop fired has one `Daily loss stop` row in indicators.csv and one log line with the loss at that moment; a larger loss on such a day is the stop working.

Fast on purpose: it does nothing during the break or after the stop, reads one indicator per
bar and writes one log line only on a day the loss stop fires.

Limits: it goes long when Supertrend is green and short when it is red (ATR `atr_length`, multiplier
`multiplier`; default 10 and 3). It has NO per-trade resting stop-loss order, NO profit target, and NO daily trade cap; do NOT copy it for a generic futures scalp or bracket-order request (write a scalper with a resting bracket stop + target + daily trade cap instead). It trades the whole futures session, evenings included, and is flat
from `flat_from` to `flat_to` (default 4 to 6 PM New York) and over weekends. Contracts = the
day's starting balance / `dollars_per_contract` (default $50,000), at least 1, fixed for the day; say
what one point of one contract is worth in dollars. The loss stop is checked every minute,
so a day can lose more than the stop by up to one minute's move. That is a fact to state, not a
question to ask. A reversal closes the held contract first and opens the new side one minute later.
"""
import math
from datetime import timedelta
from zoneinfo import ZoneInfo

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

NY = ZoneInfo("America/New_York")
BAR_MINUTES = {"minute": 1, "5 minutes": 5, "15 minutes": 15, "30 minutes": 30, "hour": 60}


def _minutes(text: str) -> int:
    hours, minutes = text.split(":")
    return int(hours) * 60 + int(minutes)


class FuturesSupertrend(Strategy):
    parameters = {
        "symbol": "MNQ",
        "bar_size": "5 minutes",  # "minute", "5 minutes", "15 minutes", "30 minutes", "hour"
        "atr_length": 10, "multiplier": 3.0,  # Supertrend settings
        "allow_short": True,
        "contracts": None,  # leave None: size follows the account; set only when the person names a number
        "dollars_per_contract": 50000,
        "daily_loss_dollars": None,  # for example 200
        "stop_check_minutes": 1,  # the loss stop and the break are watched this often; the signal once per bar
        "flat_from": "16:00", "flat_to": "18:00",  # New York time
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.set_market("us_futures")
        self.sleeptime = f'{int(p["stop_check_minutes"])}M'
        self.vars.asset = Asset(p["symbol"], asset_type=Asset.AssetType.CONT_FUTURE)
        self.vars.day = None
        self.vars.day_start = None
        self.vars.halted = False
        self.vars.last_order = None
        self.vars.bars = 0
        self.vars.first = True

    def _send(self, asset: Asset, quantity: float, side: str) -> None:
        """One order per minute at most: the first call of a new session can run twice."""
        stamp = self.get_datetime().strftime("%Y-%m-%d %H:%M")
        if stamp == self.vars.last_order:
            return
        self.vars.last_order = stamp
        self.submit_order(self.create_order(asset, quantity, side))

    def _flat(self, asset: Asset, held: float) -> None:
        """Close what is held with one order; an order already working is left alone."""
        if held == 0 or any(o.asset.symbol == asset.symbol and o.is_active() for o in self.get_orders()):
            return
        self._send(asset, abs(held), "sell" if held > 0 else "buy")

    def _record_stop(self, asset: Asset, held: float, limit: float) -> None:
        """One log line and one chart marker per stopped day, so a review reads what happened."""
        lost = self.vars.day_start - float(self.portfolio_value)
        note = (f"Daily loss stop on {self.vars.day}: down ${lost:,.0f} from the day's start of "
                f"${self.vars.day_start:,.0f} (limit ${limit:,.0f}); closing {abs(held):g} "
                "contracts and not trading again until the next session")
        self.log_message(note)
        price = self.get_last_price(asset)
        if price is not None:
            self.add_marker("Daily loss stop", float(price), color="red", symbol="x",
                            detail_text=note, asset=asset)

    def on_trading_iteration(self) -> None:
        p, asset = self.get_parameters(), self.vars.asset
        now = self.get_datetime().astimezone(NY)
        minute = now.hour * 60 + now.minute
        position = self.get_position(asset)
        held = float(position.quantity) if position else 0.0
        held_asset = position.asset if position else asset  # across a contract roll the held contract is not the next one
        if _minutes(p["flat_from"]) <= minute < _minutes(p["flat_to"]):
            self._flat(held_asset, held)  # the exchange break: stay flat, read nothing
            return
        day = (now + timedelta(minutes=1440 - _minutes(p["flat_to"]))).date()  # a day starts at flat_to
        if day != self.vars.day:
            self.vars.day, self.vars.day_start, self.vars.halted = day, float(self.portfolio_value), False
            self.vars.day_size = max(1, int(self.vars.day_start // float(p["dollars_per_contract"])))
        limit = p["daily_loss_dollars"]
        if not self.vars.halted and limit and self.vars.day_start - float(self.portfolio_value) >= float(limit):
            self.vars.halted = True
            self._record_stop(asset, held, float(limit))  # once a day at most
        if self.vars.halted:
            self._flat(held_asset, held)  # stopped for the day: flat and no new trade
            return
        if not self.vars.first and now.minute % BAR_MINUTES.get(p["bar_size"], 5) != 0:
            return  # between bars only the stop and the break are watched
        self.vars.first = False
        row = self.indicators.supertrend(
            asset, length=p["atr_length"], multiplier=p["multiplier"], timestep=p["bar_size"])
        if row is None:
            return
        values = row.as_dict()
        direction = next((v for k, v in values.items() if k.startswith("SUPERTd_")), None)
        line = next((v for k, v in values.items() if k.startswith("SUPERT_")), None)
        if direction is None or line is None or not (math.isfinite(direction) and math.isfinite(line)):
            return  # still warming up
        up = direction > 0
        self.vars.bars += 1
        if self.vars.bars % 3 == 1:  # a third of the bars is enough for the chart line and keeps long tests fast
            self.add_line("Supertrend", float(line), color="green" if up else "red", asset=asset)
        want = 1.0 if up else (-1.0 if p["allow_short"] else 0.0)
        if want * held > 0 or (want == 0 and held == 0) or any(
                o.asset.symbol == asset.symbol and o.is_active() for o in self.get_orders()):
            return  # already on the right side (size is fixed for the day, never changed while held)
        if held != 0 and want * held <= 0:
            self._flat(held_asset, held)  # a reversal closes the held contract first; the new side opens next minute
            return
        size = p["contracts"] or self.vars.day_size
        target = want * float(size)
        self._send(asset, abs(target), "buy" if target > 0 else "sell")

    def on_abrupt_closing(self) -> None:  # bot stopped: its own symbol's orders go, others stay
        sym = getattr(getattr(getattr(self, "vars", None), "asset", None), "symbol", None)
        if sym and hasattr(self, "get_orders"):
            own = [o for o in self.get_orders() if getattr(getattr(o, "asset", None), "symbol", None) == sym and o.is_active()]
            if own:
                self.cancel_open_orders(orders=own)
            return
        self.cancel_open_orders()


if __name__ == "__main__":
    if IS_BACKTESTING:
        fee = TradingFee(per_contract_fee=0.50)
        FuturesSupertrend.backtest(datasource_class=None, buy_trading_fees=[fee],
                                   sell_trading_fees=[fee], benchmark_asset=None)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(FuturesSupertrend())
        trader.run_all()
