# ruff: noqa: E501, RUF012
"""One-time next-market-open entry for a single US option or stock. Copy whole; edit only `parameters`.

Built for requests placed while US markets are closed (for example Thursday evening for
Friday's 9:30 AM ET open) where an option order cannot be submitted off-hours or the user
wants verified opening quotes, spread checks, and guaranteed single execution.

How it prevents duplicate orders:
- Persists `self.vars.entry_submitted`, `self.vars.exit_submitted`, `self.vars.completed`,
  `self.vars.entry_price`, and `self.vars.contract` as plain JSON primitives (never raw
  Asset/Order objects) and initializes defaults only when absent so scheduled restarts
  never wipe state.
- Checks `self.get_orders(statuses="open")` and `self.get_position(target)` before placing
  any order.
- Never re-enters after a take-profit, stop-loss, expiry close, or manual close.

Limits: Handles one single-leg US option or US stock entry per deployment. Multi-leg
option structures use `option-legs-example.py`. For buy-and-hold with no managed exit,
schedule a single `event_window` at 09:31 AM ET on the target trading day with
`runImmediately: false`. When `take_profit_pct` or `stop_loss_pct` is set on an option
(where broker-native brackets are unavailable), run on a regular-hours schedule so exits
can execute while `self.vars.entry_submitted` blocks any second entry.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from lumibot.components.options_helper import OptionsHelper  # type: ignore[import-not-found]
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import (  # type: ignore[import-not-found]
    Asset,
    Order,
    SmartLimitConfig,
    SmartLimitPreset,
)
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

NEW_YORK = ZoneInfo("America/New_York")


class OneTimeNextOpen(Strategy):
    parameters = {
        "asset_type": "option",  # "option" or "stock"
        "symbol": "NVDA",
        "side": "buy",  # "buy" or "sell" (mapped to buy_to_open / sell_to_open for options)
        "right": "call",  # "call" or "put" when asset_type == "option"
        "quantity": 1,  # contracts (option) or shares (stock); None sizes stock from allocation
        "allocation": 0.10,  # used only for stock when quantity is None
        "target_date": None,  # optional "YYYY-MM-DD" (New York date); None = first open session
        "entry_time": (9, 31),  # (hour, minute) ET; 09:31 avoids 09:30 opening quote noise
        "expiration": None,  # optional exact option expiry "YYYY-MM-DD"
        "strike": None,  # optional exact option strike
        "target_dte": 25,  # minimum days to expiry when expiration is None
        "strike_offset": 0.0,  # offset from nearest ATM strike (dollars or percent)
        "strike_unit": "dollars",  # "dollars" or "percent"
        "order_type": None,  # None -> "smart_limit" for options, "limit" for stocks
        "max_spread_share": 0.15,  # skip entry if (ask - bid) / mid exceeds this fraction
        "max_entry_price": None,  # optional hard price cap per contract or share
        "take_profit_pct": None,  # e.g. 0.30 for +30% take profit
        "stop_loss_pct": None,  # e.g. 0.20 for -20% stop loss
        "close_before_expiry": True,  # close option at 15:30 ET on expiration day
        "check_every": "5M",
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        self.sleeptime = p["check_every"]
        self.options_helper = OptionsHelper(self)
        if not hasattr(self.vars, "entry_submitted"):
            self.vars.entry_submitted = False
        if not hasattr(self.vars, "exit_submitted"):
            self.vars.exit_submitted = False
        if not hasattr(self.vars, "completed"):
            self.vars.completed = False
        if not hasattr(self.vars, "entry_price"):
            self.vars.entry_price = None
        if not hasattr(self.vars, "contract"):
            self.vars.contract = None

    def _now_ny(self) -> datetime:
        now = self.get_datetime()
        converted: datetime = (
            now.astimezone(NEW_YORK) if now.tzinfo is not None else now.replace(tzinfo=NEW_YORK)
        )
        return converted

    def _quote_prices(self, asset: Asset) -> tuple[float | None, float | None, float | None]:
        get_quote = getattr(self, "get_quote", None)
        if callable(get_quote):
            quote = get_quote(asset)
            if quote is not None:
                bid = getattr(quote, "bid", None)
                ask = getattr(quote, "ask", None)
                price = getattr(quote, "price", None)
                b = float(bid) if bid is not None and float(bid) > 0 else None
                a = float(ask) if ask is not None and float(ask) > 0 else None
                if b is not None and a is not None and a >= b:
                    return b, a, (b + a) / 2.0
                if price is not None and float(price) > 0:
                    return b, a, float(price)
        last = self.get_last_price(asset)
        val = float(last) if last is not None and float(last) > 0 else None
        return None, None, val

    def _has_working_order(self, asset: Asset) -> bool:
        try:
            open_orders = self.get_orders(statuses="open") or []
        except TypeError:
            open_orders = [o for o in (self.get_orders() or []) if getattr(o, "is_active", lambda: False)()]
        for order in open_orders:
            o_asset = getattr(order, "asset", None)
            if o_asset is None:
                continue
            if getattr(o_asset, "symbol", None) != asset.symbol:
                continue
            if asset.asset_type == Asset.AssetType.OPTION:
                if (
                    getattr(o_asset, "expiration", None) == asset.expiration
                    and getattr(o_asset, "strike", None) == asset.strike
                    and str(getattr(o_asset, "right", "")).upper() == str(asset.right).upper()
                ):
                    return True
            else:
                return True
        return False

    def _contract_asset(self, saved: dict) -> Asset:
        if saved.get("asset_type") == "option":
            return Asset(
                saved["symbol"],
                asset_type=Asset.AssetType.OPTION,
                expiration=date.fromisoformat(saved["expiration"]),
                strike=float(saved["strike"]),
                right=str(saved["right"]).upper(),
            )
        return Asset(saved["symbol"], asset_type=Asset.AssetType.STOCK)

    def _resolve_option_asset(self, underlying: Asset, now_ny: datetime) -> Asset | None:
        p = self.get_parameters()
        right = str(p.get("right") or "call").upper()
        if p.get("expiration") and p.get("strike") is not None:
            return Asset(
                p["symbol"],
                asset_type=Asset.AssetType.OPTION,
                expiration=date.fromisoformat(str(p["expiration"])),
                strike=float(p["strike"]),
                right=right,
            )
        spot = self.get_last_price(underlying)
        if spot is None or float(spot) <= 0:
            return None
        chains = self.get_chains(underlying)
        if not chains or not isinstance(chains, dict):
            return None
        side_chains = (chains.get("Chains") or {}).get(right) or {}
        if not side_chains:
            return None
        min_date = now_ny.date() + timedelta(days=int(p.get("target_dte") or 0))
        candidates = sorted(
            (date.fromisoformat(str(exp)), list(strikes))
            for exp, strikes in side_chains.items()
            if strikes and date.fromisoformat(str(exp)) >= min_date
        )
        if not candidates:
            return None
        offset = float(p.get("strike_offset") or 0.0)
        target_strike = (
            float(spot) * (1.0 + offset / 100.0)
            if p.get("strike_unit") == "percent"
            else float(spot) + offset
        )
        for exp_date, strikes in candidates:
            chosen = min((float(s) for s in strikes), key=lambda s: abs(s - target_strike))
            candidate = Asset(
                p["symbol"],
                asset_type=Asset.AssetType.OPTION,
                expiration=exp_date,
                strike=chosen,
                right=right,
            )
            _, _, mark = self._quote_prices(candidate)
            if mark is not None and mark > 0:
                return candidate
        return None

    def _entry_ready(self, now_ny: datetime) -> bool:
        p = self.get_parameters()
        target_date_raw = p.get("target_date")
        if target_date_raw:
            if now_ny.date() < date.fromisoformat(str(target_date_raw)):
                return False
        hour, minute = p.get("entry_time") or (9, 31)
        if self.is_backtesting and (hour, minute) == (9, 31):
            minute = 30
        return now_ny.time() >= time(int(hour), int(minute))

    def _submit_one_time_entry(self, now_ny: datetime) -> None:
        p = self.get_parameters()
        is_option = str(p.get("asset_type") or "option").lower() == "option"
        underlying = Asset(p["symbol"], asset_type=Asset.AssetType.STOCK)
        _, _, spot = self._quote_prices(underlying)
        if spot is not None:
            self.add_line("Underlying Price", spot, color="#2563eb", detail_text=f"{p['symbol']} ${spot:.2f}")

        target = self._resolve_option_asset(underlying, now_ny) if is_option else underlying
        if target is None:
            self.log_message("One-time next-open entry waiting: no priced target contract yet.", color="yellow")
            return

        if self._has_working_order(target):
            self.vars.entry_submitted = True
            return

        existing = self.get_position(target)
        if existing is not None and float(getattr(existing, "quantity", 0) or 0) != 0:
            self.vars.entry_submitted = True
            self.vars.contract = {
                "symbol": target.symbol,
                "asset_type": "option" if is_option else "stock",
                "expiration": target.expiration.isoformat() if is_option and target.expiration else None,
                "strike": float(target.strike) if is_option and target.strike is not None else None,
                "right": str(target.right).upper() if is_option and target.right else None,
            }
            return

        bid, ask, mark = self._quote_prices(target)
        if mark is None or mark <= 0:
            self.log_message(f"Skipping {target.symbol}: no usable quote yet.", color="yellow")
            return

        max_spread = p.get("max_spread_share")
        if max_spread is not None and bid is not None and ask is not None and mark > 0:
            spread_share = (ask - bid) / mark
            if spread_share > float(max_spread):
                self.log_message(
                    f"Skipping {target.symbol}: spread {spread_share:.1%} exceeds max {float(max_spread):.1%}.",
                    color="yellow",
                )
                return

        max_entry = p.get("max_entry_price")
        if max_entry is not None and mark > float(max_entry):
            self.log_message(
                f"Skipping {target.symbol}: mark ${mark:.2f} exceeds cap ${float(max_entry):.2f}.",
                color="yellow",
            )
            return

        qty = p.get("quantity")
        if qty is None:
            if is_option:
                qty = 1
            else:
                budget = float(self.get_portfolio_value() or 0.0) * float(p.get("allocation") or 0.10)
                qty = int(budget // mark)
        qty = int(qty)
        if qty <= 0:
            return

        raw_side = str(p.get("side") or "buy").lower()
        side = ("buy_to_open" if raw_side == "buy" else "sell_to_open") if is_option else raw_side
        order_type = str(p.get("order_type") or ("smart_limit" if is_option else "limit")).lower()
        order_kwargs: dict = {"time_in_force": "day"}
        if order_type == "smart_limit":
            order_kwargs["order_type"] = Order.OrderType.SMART_LIMIT
            order_kwargs["smart_limit"] = SmartLimitConfig(preset=SmartLimitPreset.NORMAL)
        elif order_type == "limit":
            order_kwargs["order_type"] = Order.OrderType.LIMIT
            limit_px = ask if (raw_side == "buy" and ask is not None) else (bid if (raw_side == "sell" and bid is not None) else mark)
            if max_entry is not None and raw_side == "buy":
                limit_px = min(limit_px, float(max_entry))
            order_kwargs["limit_price"] = round(float(limit_px), 2)
        else:
            order_kwargs["order_type"] = Order.OrderType.MARKET

        tp_pct = p.get("take_profit_pct")
        sl_pct = p.get("stop_loss_pct")
        if not is_option and raw_side == "buy" and (tp_pct is not None or sl_pct is not None):
            order_kwargs["order_class"] = (
                Order.OrderClass.BRACKET if (tp_pct is not None and sl_pct is not None) else Order.OrderClass.OTO
            )
            if tp_pct is not None:
                order_kwargs["secondary_limit_price"] = round(mark * (1.0 + float(tp_pct)), 2)
            if sl_pct is not None:
                order_kwargs["secondary_stop_price"] = round(mark * (1.0 - float(sl_pct)), 2)

        order = self.create_order(target, qty, side, **order_kwargs)
        self.submit_order(order)
        self.vars.entry_submitted = True
        self.vars.entry_price = round(float(mark), 4)
        self.vars.contract = {
            "symbol": target.symbol,
            "asset_type": "option" if is_option else "stock",
            "expiration": target.expiration.isoformat() if is_option and target.expiration else None,
            "strike": float(target.strike) if is_option and target.strike is not None else None,
            "right": str(target.right).upper() if is_option and target.right else None,
        }
        if not is_option or (tp_pct is None and sl_pct is None and not p.get("close_before_expiry")):
            self.vars.completed = True

        self.add_marker(
            "One-Time Entry",
            spot if spot is not None else mark,
            color="#16a34a" if raw_side == "buy" else "#dc2626",
            symbol="arrow-up" if raw_side == "buy" else "arrow-down",
            detail_text=f"{side} {qty} {target.symbol} @ ~${mark:.2f}",
        )

    def _manage_option_exit(self, now_ny: datetime) -> None:
        p = self.get_parameters()
        saved = self.vars.contract
        if not saved or saved.get("asset_type") != "option" or self.vars.exit_submitted:
            return
        contract = self._contract_asset(saved)
        pos = self.get_position(contract)
        if pos is None or float(getattr(pos, "quantity", 0) or 0) == 0:
            return
        if self._has_working_order(contract):
            return
        _, _, mark = self._quote_prices(contract)
        if mark is None or mark <= 0:
            return
        basis = float(getattr(pos, "avg_fill_price", None) or self.vars.entry_price or mark)
        if basis <= 0:
            return
        pnl_pct = (mark - basis) / basis
        if str(p.get("side") or "buy").lower() == "sell":
            pnl_pct = -pnl_pct
        tp_pct = p.get("take_profit_pct")
        sl_pct = p.get("stop_loss_pct")
        expiry_close = (
            bool(p.get("close_before_expiry"))
            and contract.expiration is not None
            and now_ny.date() >= contract.expiration
            and now_ny.time() >= time(15, 30)
        )
        reason = None
        if tp_pct is not None and pnl_pct >= float(tp_pct):
            reason = f"take profit {pnl_pct:.1%}"
        elif sl_pct is not None and pnl_pct <= -float(sl_pct):
            reason = f"stop loss {pnl_pct:.1%}"
        elif expiry_close:
            reason = "expiration day close"
        if reason is None:
            return

        qty = abs(int(float(getattr(pos, "quantity", 0))))
        close_side = "sell_to_close" if float(getattr(pos, "quantity", 0)) > 0 else "buy_to_close"
        order_type = str(p.get("order_type") or "smart_limit").lower()
        kwargs: dict = {"time_in_force": "day"}
        if order_type == "smart_limit":
            kwargs["order_type"] = Order.OrderType.SMART_LIMIT
            kwargs["smart_limit"] = SmartLimitConfig(preset=SmartLimitPreset.NORMAL)
        elif order_type == "limit":
            kwargs["order_type"] = Order.OrderType.LIMIT
            kwargs["limit_price"] = round(float(mark), 2)
        else:
            kwargs["order_type"] = Order.OrderType.MARKET
        self.submit_order(self.create_order(contract, qty, close_side, **kwargs))
        self.vars.exit_submitted = True
        self.vars.completed = True
        self.add_marker(
            "One-Time Exit",
            mark,
            color="#f59e0b",
            symbol="star",
            detail_text=f"{close_side} {qty} {contract.symbol} ({reason})",
        )

    def on_trading_iteration(self) -> None:
        now_ny = self._now_ny()
        if self.vars.completed:
            return
        if not self.vars.entry_submitted:
            if not self._entry_ready(now_ny):
                return
            self._submit_one_time_entry(now_ny)
            return
        self._manage_option_exit(now_ny)


if __name__ == "__main__":
    if IS_BACKTESTING:
        from lumibot.backtesting import PolygonDataBacktesting  # type: ignore[import-not-found]

        OneTimeNextOpen.backtest(
            PolygonDataBacktesting,
            datetime(2026, 3, 2),
            datetime(2026, 3, 10),
            benchmark_asset="SPY",
            show_plot=False,
            show_tearsheet=False,
            save_tearsheet=False,
        )
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]

        trader = Trader()
        trader.add_strategy(OneTimeNextOpen())
        trader.run_all()
