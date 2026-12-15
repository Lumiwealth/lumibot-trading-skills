# ruff: noqa: E501, RUF012
"""Option structure from a list of legs. Complete and tested: copy it whole, then change only `parameters`.

Any structure on one underlying is one row per leg in `legs`: a spread, a ratio
spread, a straddle or strangle, an iron condor, a butterfly, a calendar.
All legs go out as one package, so they fill together or not at all, and the
whole package is closed together. It holds one package at a time.

Each leg is (right, strike offset, contracts, expiry):
- right: "call" or "put"
- strike offset: above (+) or below (-) the strike nearest the price, in dollars, or in
  percent of that strike when `strike_unit` is "percent" (then the nearest listed strike is used;
  "7 percent in the money" on a call is -7)
- contracts: positive = bought, negative = sold
- unit (optional 5th item): "delta" = pick the strike whose delta is nearest offset/100 (16 = 16 delta; calls
  above the price, puts below), "wing" = offset dollars from this right's previous leg (the protecting
  leg of a delta-picked short); leave it out to use `strike_unit`
- expiry: "near" (the first expiry on or after this Friday, or, when `expiry_days` is set,
  the first one at least that many days out: "about a month out" is 30; 0 = expires today,
  and a day with no expiry today is skipped) or "far" (the first one at least `far_min_days`
  out, for calendars)

A monthly bot that rolls: entry_weekday None, exit_rule "expiry" (close the whole package at
15:30 on its expiry day, so no leg is assigned into shares, and open the next one the following
day), expiry_days 30.

A same-day (0DTE) bot: entry_weekday None, exit_rule "expiry", expiry_days 0, and `take_profit` /
`stop_loss` when asked for. It opens one package each day from 10:00, closes it at the target, the
stop or `close_time`, whichever comes first, and opens the next one the following day.

Size: when the person says how much of the account to risk per trade ("risk 30 percent of my account on each trade" is 0.30), `risk_fraction` sizes each package so its worst loss at expiry is
that share of the account (0.10 = 33 spreads of $300 max loss on $100,000), never more than the cash, at
least 1, and the log says how many. With no size stated, or a contract count ("one contract", "2 spreads"), risk_fraction stays
None and the legs give the counts. A package whose loss has no limit (more calls
sold than bought) or with two expiries keeps the legs' own counts.

Orders: smart_limits stays False unless the person asks for limit or smart limit orders (a package worked from the mid price can go unfilled all day, most often same-day ones).

Limits: it holds one package at a time; it trades only strikes and expiries the data lists, and skips a day when one is missing; when the first expiry `expiry_days` out has no price yet (a newly listed daily expiry), it uses the next one within a week that has; a package is closed on its expiry day at `close_time` (15:30; the last half hour of a short trading day; the next session when Friday is a holiday) whatever the exit rule, never left to be assigned, and none is opened on its expiry day after that time; `take_profit` and `stop_loss` are checked every 15 minutes against the legs' quote mid or last price, so an exit can be a little past the level; and if an option is assigned or exercised anyway the shares are closed at the next check; options need the customer's own Alpaca or Polygon data.

Limits when check_every is "1D": it runs once a day at the open, so it enters and gets out on that one check, not at 15:30; a smart limit order is worked for a few minutes during that run and does not stay working at the broker until the next run, so an order that does not fill is cancelled and that trade is missed.

Examples: bull call spread [("call", 0, 1, "near"), ("call", 10, -1, "near")];
call ratio spread, sell 1 in the money and buy 2 at the money
[("call", -10, -1, "near"), ("call", 0, 2, "near")];
iron condor [("put", -20, 1, "near"), ("put", -10, -1, "near"), ("call", 10, -1, "near"), ("call", 20, 1, "near")];
same-day put credit spread, sell half a percent below the price and buy 1 percent below
[("put", -0.5, -1, "near"), ("put", -1, 1, "near")] with strike_unit "percent" and expiry_days 0.
16-delta iron condor with 10-dollar wings [("put", 16, -1, "near", "delta"), ("put", -10, 1, "near", "wing"),
("call", 16, -1, "near", "delta"), ("call", 10, 1, "near", "wing")]; buy the 50 delta call, sell the 30 delta call
[("call", 50, 1, "near", "delta"), ("call", 30, -1, "near", "delta")].
When the customer says "in the money" or "out of the money" with no distance, use strike_unit "percent" and 5 (a call 5 percent in the money is -5).
"""
from datetime import date, datetime, timedelta
from itertools import pairwise

from lumibot.components.options_helper import OptionsHelper  # type: ignore[import-not-found]
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import (  # type: ignore[import-not-found]
    Asset,
    Order,
    SmartLimitConfig,
    SmartLimitPreset,
)
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class OptionLegs(Strategy):
    parameters = {
        "symbol": "SPY",
        "legs": [("call", 0, 1, "near"), ("call", 10, -1, "near")],
        "entry_weekday": 0,  # 0 = Monday ... 4 = Friday; None = the first day it is flat
        "exit_rule": "friday",  # "friday" (close at 15:30), "trend_lost" (close below the average) or "expiry" (close on expiry day, open the next package the following day)
        "strike_unit": "dollars",  # "dollars" or "percent" of the strike nearest the price
        "expiry_days": None,  # None = "near" legs use this Friday's expiry (weekly bots, calendars); N = first expiry N+ days out; 0 = same-day only (0DTE)
        "take_profit": None,  # None, or close when the gain reaches this share of the credit received or debit paid (0.5 = half)
        "stop_loss": None,  # None, or close when NET LOSS reaches this multiple of credit/debit (credit trades: "stop at 2x credit" = close when cost hits 2x credit = 1x net loss -> stop_loss=1.0; "3x credit" -> 2.0)
        "close_time": (15, 30),  # (hour, minute) New York time for the "friday" and "expiry" closes
        "far_min_days": 25,  # the "far" expiry is the first one at least this many days out
        "vix_rule": None,  # None, ("under", level) or ("over", level); a third item names another index, e.g. ("under", 15, "VIX1D")
        "greek_rule": None,  # None, or (greek, leg number from 0, "under"/"over", level): open only then, e.g. ("gamma", 0, "under", 0.02); delta uses its size
        "max_spread_share": None,  # None, or skip when (ask - bid) / mid is above this on any leg
        "trend_days": None,  # None, or only enter above this many days' average close
        "smart_limits": False,  # work entry and exit from the mid price instead of market orders
        "check_every": "15M",
        "risk_fraction": None,  # None = exactly the legs' contracts; else packages = account x this / worst loss per package  # "1D" = one check a day at the open ("it only needs to run once a day")
    }

    def initialize(self) -> None:
        self.sleeptime = self.get_parameters()["check_every"]
        self.options_helper = OptionsHelper(self)
        self.vars.legs = None
        self.vars.expiry = None
        self.vars.closed_on = None
        self.vars.cost = None
        self.vars.opened_on = None
        self.vars.closing = False
        self.vars.close_order_ids = []

    def _leg_price(self, asset: Asset) -> float | None:
        """Current mark for one option leg: quote mid when bid/ask exist, else last trade."""
        get_quote = getattr(self, "get_quote", None)
        if callable(get_quote):
            quote = get_quote(asset)
            if quote is not None:
                bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
                if bid is not None and ask is not None and bid >= 0 and ask > 0 and ask >= bid:
                    return (float(bid) + float(ask)) / 2.0
                mid = getattr(quote, "mid_price", None)
                if mid is not None and mid > 0:
                    return float(mid)
                price = getattr(quote, "price", None)
                if price is not None and price > 0:
                    return float(price)
        last = self.get_last_price(asset)
        return float(last) if last is not None else None

    @staticmethod
    def _spread_prices_valid(legs: list, prices: list[float]) -> bool:
        """Reject impossible vertical-spread quotes where strikes invert or exceed strike width."""
        groups: dict[tuple[str, str, str], list[tuple[float, float]]] = {}
        for (asset, _contracts), price in zip(legs, prices, strict=True):
            if price is None or price < 0:
                return False
            strike = getattr(asset, "strike", None)
            right = getattr(asset, "right", None)
            if strike is None or right is None:
                continue
            key = (str(asset.symbol), str(asset.expiration), str(right).lower())
            groups.setdefault(key, []).append((float(strike), float(price)))
        for (_sym, _exp, right_str), pairs in groups.items():
            if len(pairs) < 2:
                continue
            ordered = sorted(pairs, key=lambda item: item[0])
            is_call = right_str.startswith("c")
            for (k1, p1), (k2, p2) in pairwise(ordered):
                dk = k2 - k1
                if dk <= 0:
                    continue
                diff = (p1 - p2) if is_call else (p2 - p1)
                if diff < -1e-6 or diff > dk + 1e-4:
                    return False
        return True

    def _value(self, legs: list) -> float | None:
        """What the package costs to own now, per unit (negative = a credit); None when a leg has no price or quotes violate no-arbitrage bounds."""
        prices: list[float] = []
        for asset, _ in legs:
            price = self._leg_price(asset)
            if price is None:
                return None
            prices.append(price)
        if not self._spread_prices_valid(legs, prices):
            self.log_message("Skipped: option spread quote violates strike-width no-arbitrage bounds")
            return None
        return float(sum(price * contracts for price, (_, contracts) in zip(prices, legs, strict=True)))

    def _target_or_stop(self) -> str | None:
        p, cost = self.get_parameters(), self.vars.cost
        if not cost or not (p["take_profit"] or p["stop_loss"]):
            return None
        value = self._value(self.vars.legs)
        if value is None:
            return None
        gain = (value - cost) / abs(cost)
        if p["take_profit"] and gain >= p["take_profit"]:
            return "profit target"
        if p["stop_loss"] and gain <= -p["stop_loss"]:
            return "stop"
        return None

    @staticmethod
    def _as_date(value: object) -> date:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()

    def _short_day_last_half_hour(self, now: datetime) -> bool:
        """The last 30 minutes of a session that ends early (13:00 the day after Thanksgiving)."""
        try:
            left = self.broker.get_time_to_close()
        except Exception:
            return False
        if left is None or not 0 < left <= 1800:
            return False
        close = now + timedelta(seconds=left)
        return (close.hour, close.minute) < (16, 0)

    def _above_average(self) -> bool | None:
        p = self.get_parameters()
        stock = Asset(p["symbol"])
        bars = self.get_historical_prices(stock, p["trend_days"], "day")
        if bars is None or bars.df is None or len(bars.df) < p["trend_days"]:
            return None
        avg = float(bars.df["close"].tail(p["trend_days"]).mean())
        self.add_line(f"SMA {p['trend_days']}", avg, color="blue", detail_text=f"{p['trend_days']}d trend average", asset=stock)
        price = self.get_last_price(stock)
        return bool(price and price > avg)

    def _plot_package(self, stock: Asset, legs: list, cost: float | None) -> None:
        short_strikes = [float(a.strike) for a, c in legs if c < 0]
        long_strikes = [float(a.strike) for a, c in legs if c > 0]
        if short_strikes:
            self.add_line("Short Strike", short_strikes[0], color="red", style="dashed",
                          detail_text=f"Short {short_strikes[0]:g}", asset=stock)
        if long_strikes:
            self.add_line("Long Strike", long_strikes[0], color="blue", style="dashed",
                          detail_text=f"Long {long_strikes[0]:g}", asset=stock)
        if cost is not None:
            self.add_line("Spread Value", float(-cost if cost < 0 else cost), color="purple",
                          plot_name="Spread Value", detail_text="Opening credit" if cost < 0 else "Opening debit", asset=stock)

    def on_trading_iteration(self) -> None:
        p, now = self.get_parameters(), self.get_datetime()
        daily = p["check_every"] == "1D"  # one check a day: the time-of-day conditions below do not apply
        late = (now.hour, now.minute) >= tuple(p["close_time"]) or self._short_day_last_half_hour(now)
        stock = Asset(p["symbol"])
        shares = self.get_position(stock)
        if shares is not None and shares.quantity:
            # This bot never trades shares, so any it holds came from an option that was assigned
            # or exercised. Close them before anything else; no new package opens this bar.
            if not any(o.is_active() and o.asset.asset_type == "stock" for o in self.get_orders()):
                side = Order.OrderSide.SELL if shares.quantity > 0 else Order.OrderSide.BUY
                self.submit_order(self.create_order(stock, abs(shares.quantity), side))
                self.log_message("Closed shares left by an assigned or exercised option")
            return
        self._forget_unfilled()
        if self.vars.legs:
            if now.date() > self.vars.expiry:  # already expired: nothing is left to close
                self._clear_package()
                self.vars.closed_on = now.date()
                return
            if self.vars.closing:
                if any(o.is_active() for o in self.get_orders()):
                    return  # close order is still working at the broker
                remaining = [(asset, contracts) for asset, contracts in self.vars.legs if self.get_position(asset)]
                if not remaining:
                    self._clear_package()
                    return
                if self.vars.close_order_ids or (self.vars.closed_on and now.date() > self.vars.closed_on):
                    self.vars.close_order_ids = self._send(remaining, closing=True)
                    self.vars.closed_on = now.date()
                return
            self._plot_package(stock, self.vars.legs, self.vars.cost)
            reason = self._target_or_stop()
            # Whatever the exit rule, close on the expiry day so nothing is assigned into shares.
            expiry_exit = now.date() == self.vars.expiry and (daily or late)
            new_week = now.isocalendar()[:2] != self.vars.opened_on.isocalendar()[:2]  # Friday was a holiday
            friday_exit = p["exit_rule"] == "friday" and ((now.weekday() == 4 and (daily or late)) or new_week)
            trend_exit = p["exit_rule"] == "trend_lost" and (daily or now.hour >= 10) and self._above_average() is False
            if reason or expiry_exit or friday_exit or trend_exit:
                exit_label = reason or ("expiry" if expiry_exit else "friday close" if friday_exit else "trend lost")
                self.vars.close_order_ids = self._send(self.vars.legs, closing=True)
                spot = self.get_last_price(stock)
                if spot:
                    self.add_marker("Option Exit", float(spot), color="red", symbol="arrow-down",
                                    detail_text=f"Closed: {exit_label}", asset=stock)
                self.vars.closing, self.vars.closed_on = True, now.date()  # retain legs until flat; no second package today
                if reason:
                    self.log_message(f"Closed: {reason}")
            return
        if self.vars.closed_on == now.date():
            return  # the next package opens the following day
        if (not daily and now.hour < 10) or (p["entry_weekday"] is not None and now.weekday() != p["entry_weekday"]):
            return
        if p["vix_rule"]:
            index = p["vix_rule"][2] if len(p["vix_rule"]) > 2 else "VIX"
            vix = self.get_last_price(Asset(index, asset_type="index"))
            if vix is not None:
                self.add_line(index, float(vix), color="purple", plot_name=index, detail_text=f"{index} level", asset=stock)
                self.add_line(f"{index} Limit", float(p["vix_rule"][1]), color="gray", style="dashed", plot_name=index, asset=stock)
            if vix is None or (p["vix_rule"][0] == "under") != (vix < p["vix_rule"][1]):
                return
        if p["trend_days"] and not self._above_average():
            return
        legs = self._pick(now)
        if not legs:
            return
        if p["greek_rule"] and not self._greek_ok(legs):
            return
        if p["max_spread_share"] is not None:
            for asset, _ in legs:
                quote = self.get_quote(asset)
                bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
                if not bid or not ask or (ask - bid) / ((ask + bid) / 2) > p["max_spread_share"]:
                    self.log_message("Skipped: the bid and ask are too far apart")
                    return
        expiry = min(self._as_date(asset.expiration) for asset, _ in legs)
        if expiry == now.date() and late:
            return  # too late to open something that expires today
        cost = self._value(legs)
        if (p["take_profit"] or p["stop_loss"]) and (cost is None or abs(cost) < 0.01):
            self.log_message("Skipped: no price to measure the target or stop from")
            return
        count = self._packages(legs, cost)
        if count > 1:
            legs = [(asset, contracts * count) for asset, contracts in legs]
            cost = cost * count if cost is not None else None
        self._send(legs, closing=False)
        self._plot_package(stock, legs, cost)
        spot = self.get_last_price(stock)
        if spot:
            strikes_note = "/".join(f"{float(a.strike):g}{str(a.right)[0].upper()}" for a, _ in legs)
            self.add_marker("Option Entry", float(spot), color="green", symbol="arrow-up",
                            detail_text=f"Opened {strikes_note} exp {expiry}", asset=stock)
        self.vars.legs, self.vars.expiry, self.vars.cost = legs, expiry, cost
        self.vars.opened_on = now.date()
        self.vars.closing = False
        self.vars.close_order_ids = []

    @staticmethod
    def _worst_loss(legs: list, cost: float | None) -> float | None:
        """Worst loss at expiry per package, in dollars; None when it has no limit or no price."""
        if cost is None or len({str(asset.expiration) for asset, _ in legs}) != 1:
            return None
        if sum(c for asset, c in legs if str(asset.right).lower() == "call") < 0:
            return None  # more calls sold than bought: the loss grows without limit

        def payoff(price: float) -> float:
            return float(sum(c * (max(0.0, price - a.strike) if str(a.right).lower() == "call" else max(0.0, a.strike - price))
                             for a, c in legs))
        # A package never risks less than its debit. In a ratio (more bought than sold) a credit is not
        # counted: a stale deep in-the-money price can make it look almost as big as the strike gap.
        ratio = sum(c for _, c in legs if c > 0) != -sum(c for _, c in legs if c < 0)
        worst = (max(cost, 0.0) if ratio else cost) - min(payoff(s) for s in [0.0, *(float(a.strike) for a, _ in legs)])
        worst = max(worst, cost)
        return worst * 100 if worst > 0.005 else None

    def _packages(self, legs: list, cost: float | None) -> int:
        """How many packages: account x risk_fraction / worst loss, capped by cash, at least 1."""
        fraction = self.get_parameters().get("risk_fraction")
        if not fraction:
            return 1
        loss = self._worst_loss(legs, cost)
        same_strike = len({(a.strike, str(a.right).lower(), str(a.expiration)) for a, _ in legs}) < len(legs)
        if not loss or loss < 1.0 or same_strike:
            self.log_message("Size: not sized up (no clear worst loss for this package), trading the legs' own counts")
            return 1
        try:
            account, cash = float(self.get_portfolio_value()), float(self.get_cash())
        except Exception:
            return 1
        debit = max(cost or 0.0, 0.0) * 100
        caps = [int(account * fraction // loss), int(cash // loss)]
        if debit > 0:
            caps += [int(account * fraction // debit), int(cash // debit)]  # the total debit fits the risk share and the cash
        count = max(1, min(caps))
        self.log_message(f"Size: {count} packages, about {fraction:.0%} of the account at risk "
                         f"(worst loss ${loss:,.0f} each, ${count * loss:,.0f} in all)")
        return count

    def _clear_package(self) -> None:
        self.vars.legs = None
        self.vars.closing = False
        self.vars.close_order_ids = []

    def _forget_unfilled(self) -> None:
        if not self.vars.legs:
            return
        if self.vars.closing:
            if not any(self.get_position(asset) for asset, _ in self.vars.legs):
                self._clear_package()
            return
        # An entry that was cancelled or never filled (a smart limit can time out) is not a held package.
        if (
            not any(o.is_active() for o in self.get_orders())
            and not any(self.get_position(asset) for asset, _ in self.vars.legs)
        ):
            self.log_message("The entry order did not fill, so nothing is held; it tries again on the next entry day")
            self._clear_package()

    def before_market_closes(self) -> None:
        self._forget_unfilled()
        # The last minutes of every day, early closes included (15:30 never comes on a 1 PM close):
        # a package still held on its expiry day, or on a Friday it should be out by, is closed now.
        p, today = self.get_parameters(), self.get_datetime().date()
        if self.vars.legs and not self.vars.closing and (today >= self.vars.expiry or (p["exit_rule"] == "friday" and today.weekday() == 4)):
            stock = Asset(p["symbol"])
            self.vars.close_order_ids = self._send(self.vars.legs, closing=True)
            spot = self.get_last_price(stock)
            if spot:
                self.add_marker("Option Exit", float(spot), color="red", symbol="arrow-down",
                                detail_text="Closed before market close", asset=stock)
            self.vars.closing, self.vars.closed_on = True, today

    def _greek_ok(self, legs: list) -> bool:
        name, index, side, level = self.get_parameters()["greek_rule"]
        asset = legs[index][0]
        greeks = self.get_greeks(asset, underlying_price=self.get_last_price(Asset(asset.symbol)))
        value = (greeks or {}).get(name)
        if value is None:
            self.log_message(f"Skipped: no {name} for {asset.strike} {asset.right}")
            return False
        value = abs(value) if name == "delta" else value
        if (side == "under") != (value < level):
            self.log_message(f"Skipped: {name} {value:.4f} is not {side} {level}")
            return False
        return True

    def _by_delta(self, expiry: date, strikes: list, right: str, target: float, price: float, chains: object = None) -> float | None:
        target_delta = abs(float(target)) if right == "call" else -abs(float(target))
        best = self.options_helper.find_strike_for_delta(
            underlying_asset=Asset(self.get_parameters()["symbol"]),
            underlying_price=float(price),
            target_delta=target_delta,
            expiry=expiry,
            right=right,
            chains=chains,
        )
        return float(best) if best is not None else None

    def _pick(self, now: datetime) -> list | None:
        """The listed contracts for every leg, or None when any strike or expiry is missing."""
        p = self.get_parameters()
        price = self.get_last_price(Asset(p["symbol"]))
        chains = self.get_chains(Asset(p["symbol"]))
        if not price or not chains:
            return None
        today = now.date()
        friday = today + timedelta(days=(4 - today.weekday()) % 7)
        by_expiry = {self._as_date(k): sorted(float(s) for s in v) for k, v in chains["Chains"]["CALL"].items()}
        days = p["expiry_days"]
        first_near = friday if days is None else today + timedelta(days=days)
        near = sorted(e for e in by_expiry if e >= first_near and (days != 0 or e == today))
        far = sorted(e for e in by_expiry if (e - today).days >= p["far_min_days"])
        if not near or (any(leg[3] == "far" for leg in p["legs"]) and not far):
            return None
        # A "N days out" expiry can be a newly listed daily one that has no price yet (it has not
        # traded): use the next expiry within a week whose legs all have a price.
        tries = [e for e in near if days and (e - near[0]).days <= 7] or near[:1]
        first = None
        for expiry in tries:
            legs = self._legs_at(expiry, far[0] if far else None, by_expiry, price, chains)
            if legs and all(self._leg_price(asset) is not None for asset, _ in legs):
                return legs
            first = first or legs
        return first

    def _legs_at(self, near: date, far: date | None, by_expiry: dict, price: float, chains: object) -> list | None:
        p = self.get_parameters()
        middle = min(by_expiry[near], key=lambda s: abs(s - price))
        legs: list = []
        last: dict = {}
        for right, offset, contracts, which, *unit_override in p["legs"]:
            expiry = near if which == "near" else far
            if expiry is None:
                return None
            unit = unit_override[0] if unit_override else p["strike_unit"]
            strikes = by_expiry[expiry]
            if unit == "delta":
                strike = self._by_delta(expiry, strikes, right, offset / 100, price, chains=chains)
            elif unit == "wing":
                strike = last[right] + offset if right in last else None
            elif unit == "percent":
                strike = min(strikes, key=lambda s: abs(s - middle * (1 + offset / 100)))
            else:
                strike = middle + offset
            if strike is None or strike not in strikes:
                return None
            last[right] = strike
            legs.append((Asset(p["symbol"], asset_type="option", expiration=expiry, strike=strike, right=right), contracts))
        return legs

    def _send(self, legs: list, closing: bool) -> list[str]:
        smart, orders = self.get_parameters()["smart_limits"], []
        for asset, contracts in legs:
            if closing:
                side = Order.OrderSide.SELL_TO_CLOSE if contracts > 0 else Order.OrderSide.BUY_TO_CLOSE
            else:
                side = Order.OrderSide.BUY_TO_OPEN if contracts > 0 else Order.OrderSide.SELL_TO_OPEN
            if smart:
                orders.append(self.create_order(asset, abs(contracts), side, order_type=Order.OrderType.SMART_LIMIT,
                                                smart_limit=SmartLimitConfig(preset=SmartLimitPreset.NORMAL)))
            else:
                orders.append(self.create_order(asset, abs(contracts), side))
        if smart:
            # One package worked from the net mid price: all legs fill together or not at all.
            self.submit_order(orders, is_multileg=True)
        else:
            self.submit_orders(orders, is_multileg=True)
        return [str(oid) for order in orders if (oid := getattr(order, "identifier", None))]


if __name__ == "__main__":
    if IS_BACKTESTING:
        OptionLegs.backtest(datasource_class=None, benchmark_asset=OptionLegs.parameters["symbol"])
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(OptionLegs())
        trader.run_all()
