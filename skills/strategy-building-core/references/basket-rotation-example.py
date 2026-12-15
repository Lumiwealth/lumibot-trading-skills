# ruff: noqa: E501, RUF012
"""Several holdings at once. Complete and tested: copy it whole, then change only `parameters`.

Two uses, one file:
- Fixed basket: hold every symbol in `symbols` at equal weights (or `weights`) and
  bring them back to target on a schedule ("25% each, rebalance every Monday").
- Rotation: set `pick_top` to hold only the strongest few by gain over `rank_days`
  trading days, split evenly ("every Monday buy the two with the biggest gains").
- Drift band, no schedule ("only rebalance when one is more than 5% off"): set
  `rebalance` to "day" and `drift_tolerance` to 0.05. It then checks every day and
  trades a holding only when it is more than 5 points of the account from target.

The money is always split across the holdings; it never goes all into the first
one. Sells go first and buys wait for them to fill, so buys only spend cash that
is really there. Stocks and ETFs trade whole shares.

Limits: ranks only by gain over `rank_days` with no 200-day moving-average
proximity or distance filter, no minimum YTD or return filter, and no
per-holding trailing stop or stop-loss order. When the customer asks for any of
those rules, write a strategy that implements every requested filter and resting
stop instead of saving this ready file unchanged.
"""
import math

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset, TradingFee  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class BasketRotation(Strategy):
    parameters = {
        "symbols": ["SPY", "QQQ", "IWM", "EFA", "TLT"],
        "asset_type": "stock",  # "stock" (also ETFs) or "crypto"
        "weights": None,  # for example {"SPY": 0.4, "TLT": 0.4, "GLD": 0.2}; None = equal parts
        "pick_top": None,  # None = hold them all; 2 = hold only the 2 strongest
        "rank_days": 20,  # trading days of gain used to rank when pick_top is set
        "rebalance": "week",  # "day", "week" or "month"
        "rebalance_weekday": 0,  # 0 = Monday (used when rebalance is "week")
        "buy_at_start": True,  # invest on the first run instead of waiting for the schedule
        "max_budget": None,  # dollar cap on what the bot may hold; None = the whole account
        "cash_buffer": 0.02,  # share kept in cash so fees and price moves fit
        "drift_tolerance": 0.02,  # holdings this close to target (share of account) are left alone
    }

    def initialize(self) -> None:
        p = self.get_parameters()
        crypto = p["asset_type"] == "crypto"
        if crypto:
            self.set_market("24/7")
        self.sleeptime = "1D"  # daily bars, fast backtest
        self.vars.quote = Asset("USD", asset_type=Asset.AssetType.FOREX) if crypto else None
        self.vars.period_done = None  # the day, week or month already handled
        self.vars.targets = None  # {symbol: weight} while a rebalance is still being finished
        self.vars.started = False

    def _asset(self, symbol: str) -> Asset:
        kind = Asset.AssetType.CRYPTO if self.get_parameters()["asset_type"] == "crypto" else Asset.AssetType.STOCK
        return Asset(symbol, asset_type=kind)

    def _period(self) -> tuple | None:
        """The current rebalance period when today is a rebalance day, else None."""
        p, today = self.get_parameters(), self.get_datetime().date()
        if p["rebalance"] == "day":
            return (today.isoformat(),)
        if p["rebalance"] == "month":
            return (today.year, today.month)  # first run the bot gets in a new month
        return tuple(today.isocalendar()[:2]) if today.weekday() == p["rebalance_weekday"] else None

    def _choose_targets(self) -> dict | None:
        p = self.get_parameters()
        symbols = list(p["symbols"])
        if p["pick_top"]:
            today, gains = self.get_datetime().date(), {}
            # One grouped request for the whole list: asking per symbol in a loop is slow.
            quote, assets = self.vars.quote, {symbol: self._asset(symbol) for symbol in symbols}
            wanted = [(asset, quote) if quote else asset for asset in assets.values()]
            found = self.get_historical_prices_for_assets(wanted, p["rank_days"] + 5, "day") or {}
            for symbol, asset in assets.items():
                bars = found.get(asset)
                if bars is None and quote:
                    bars = found.get((asset, quote))
                if bars is None or bars.df is None:
                    continue
                close = bars.df.loc[bars.df.index.date < today, "close"].dropna()  # finished days only
                if len(close) > p["rank_days"]:
                    gains[symbol] = float(close.iloc[-1]) / float(close.iloc[-p["rank_days"] - 1]) - 1
            if len(gains) < p["pick_top"]:
                return None  # not enough history yet
            symbols = sorted(gains, key=gains.get, reverse=True)[: p["pick_top"]]  # type: ignore[arg-type]
            return {symbol: 1 / len(symbols) for symbol in symbols}
        weights = p["weights"] or {symbol: 1 / len(symbols) for symbol in symbols}
        total = sum(float(value) for value in weights.values())
        return {symbol: float(value) / total for symbol, value in weights.items()}

    def _quantity(self, dollars: float, price: float) -> float:
        units = dollars / price
        if self.get_parameters()["asset_type"] == "crypto":
            return math.floor(units * 1_000_000) / 1_000_000
        return float(math.floor(units))

    def on_trading_iteration(self) -> None:
        p = self.get_parameters()
        if self.vars.targets is None:
            period = self._period()
            first = p["buy_at_start"] and not self.vars.started
            if not first and (period is None or period == self.vars.period_done):
                return
            targets = self._choose_targets()
            if targets is None:
                return
            self.vars.targets, self.vars.started = targets, True
            self.vars.period_done = period if period is not None else self.vars.period_done
        if any(order.is_active() for order in self.get_orders()):
            return  # wait for the last orders before sending more

        targets, quote = self.vars.targets, self.vars.quote
        account = float(self.portfolio_value)
        budget = min(account, float(p["max_budget"])) if p["max_budget"] else account
        budget *= 1 - float(p["cash_buffer"])
        held, prices = {}, {}
        for position in self.get_positions():
            if position.asset.symbol in p["symbols"] and float(position.quantity) > 0:
                held[position.asset.symbol] = float(position.quantity)
        for symbol in set(targets) | set(held):
            price = self.get_last_price(self._asset(symbol), quote=quote)
            if price is None or float(price) <= 0:
                self.log_message(f"No price for {symbol} yet; trying again on the next check.")
                return
            prices[symbol] = float(price)

        sells, buys = [], []
        for symbol in sorted(set(targets) | set(held)):
            gap = budget * targets.get(symbol, 0.0) - held.get(symbol, 0.0) * prices[symbol]
            if symbol not in targets:
                sells.append((symbol, held[symbol]))  # no longer wanted: sell all of it
            elif abs(gap) < account * float(p["drift_tolerance"]):
                continue
            elif gap < 0:
                sells.append((symbol, min(held[symbol], self._quantity(-gap, prices[symbol]))))
            else:
                buys.append((symbol, gap))
        sells = [(symbol, quantity) for symbol, quantity in sells if quantity > 0]
        if sells:
            for symbol, quantity in sells:
                self.submit_order(self.create_order(self._asset(symbol), quantity, "sell", quote=quote))
            return  # buys wait until these sales have filled
        cash = float(self.cash) * (1 - float(p["cash_buffer"]) / 2)
        wanted = sum(dollars for _, dollars in buys)
        scale = min(1.0, cash / wanted) if wanted > 0 else 0.0  # never spend more than the cash on hand
        for symbol, dollars in buys:
            quantity = self._quantity(dollars * scale, prices[symbol])
            if quantity > 0:
                self.submit_order(self.create_order(self._asset(symbol), quantity, "buy", quote=quote))
        self.add_marker("Rebalance", account, color="blue", symbol="star",
                        detail_text=", ".join(f"{symbol} {weight:.0%}" for symbol, weight in targets.items()))
        self.vars.targets = None


if __name__ == "__main__":
    is_crypto = BasketRotation.parameters["asset_type"] == "crypto"
    if IS_BACKTESTING:
        if is_crypto:
            fee = TradingFee(percent_fee=0.001)
            BasketRotation.backtest(datasource_class=None, buy_trading_fees=[fee], sell_trading_fees=[fee],
                                    quote_asset=Asset("USD", asset_type=Asset.AssetType.FOREX), benchmark_asset=None)
        else:
            BasketRotation.backtest(datasource_class=None, benchmark_asset="SPY")
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(BasketRotation(quote_asset=Asset("USD", asset_type=Asset.AssetType.FOREX))
                            if is_crypto else BasketRotation())
        trader.run_all()
