# ruff: noqa: E501, RUF012
"""Screen companies on their numbers, hold the best few. Complete: copy it whole, then change only `parameters`.

"Only buy stocks with a P/E under 20", "fast growing companies with low debt".
Every number comes from LumiBot (`self.fundamentals`): SEC filings that were
public on that date, with that day's price for price ratios. Never type company
numbers (share counts, market caps, earnings) into the code.

`rules` is the screen: metric name -> ["<" or ">", number]. A company missing a
number is left out, never assumed to pass. `rank_by` picks which passing
companies to hold; `pick_top` is how many. Metric names are exactly these
(any other name is an error): ttm_revenue, ttm_net_income, ttm_eps_diluted,
revenue_growth_yoy, gross_margin, net_margin, ttm_free_cash_flow, debt_to_equity,
current_ratio, shares_outstanding, book_value_per_share, market_cap, pe_ratio,
ps_ratio, pb_ratio. Growth and margins are fractions (0.2 means 20%).
"""
from typing import Any

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class FundamentalsScreen(Strategy):
    parameters = {
        "universe": ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "LLY", "AVGO", "COST", "NFLX",
                     "AMD", "CRM", "JPM", "WMT", "XOM", "UNH", "PG", "JNJ", "HD", "KO"],
        "rules": {"revenue_growth_yoy": [">", 0.20], "debt_to_equity": ["<", 0.5]},
        "rank_by": "revenue_growth_yoy",
        "rank_highest_first": True,
        "pick_top": 5,
        "rebalance": "month",  # "week" or "month"
        "cash_buffer": 0.02,
    }

    def initialize(self) -> None:
        self.sleeptime = "1D"
        self.vars.period = None

    def on_trading_iteration(self) -> None:
        p = self.get_parameters()
        now = self.get_datetime()
        period = (now.year, now.month) if p["rebalance"] == "month" else tuple(now.isocalendar()[:2])
        if self.vars.period == period:
            buy_rebalance_targets(self, float(p["cash_buffer"]))  # buys left over from the last rebalance
            return
        self.vars.period = period

        columns = list(dict.fromkeys([*p["rules"], p["rank_by"]]))
        table = self.fundamentals.get_metrics_table(p["universe"], columns)
        targets = passing_companies(table, p["rules"], p["rank_by"], p["rank_highest_first"], int(p["pick_top"]))
        if not targets:
            self.log_message("No company passes the screen. Moving to cash.")
            self.sell_all()
            return
        self.log_message(f"Passing the screen: {targets}")
        rebalance_equal_weight(self, targets, float(p["cash_buffer"]))


def passing_companies(table: Any, rules: dict, rank_by: str, highest_first: bool, count: int) -> list[str]:
    """The companies that pass every rule, best `count` first. A missing number is left out, never
    zero, and so is a price ratio at or under zero: a negative P/E means the company loses money,
    which is not cheap."""
    columns = list(dict.fromkeys([*rules, rank_by]))
    table = table[columns].astype(float).dropna()
    for ratio in {"pe_ratio", "ps_ratio", "pb_ratio"} & set(columns):
        table = table[table[ratio] > 0]
    for metric, (sign, limit) in rules.items():
        table = table[table[metric] < limit] if sign == "<" else table[table[metric] > limit]
    ranked = table[rank_by]
    return list((ranked.nlargest(count) if highest_first else ranked.nsmallest(count)).index)


def rebalance_equal_weight(strategy: Strategy, targets: list[str], cash_buffer: float = 0.02) -> None:
    """Sell what is not a target and trim what is too big. The buys come from cash the account
    really has: on this run when nothing had to be sold, otherwise on the next run."""
    budget = strategy.get_portfolio_value() * (1 - max(cash_buffer, 0.02)) / len(targets)
    sold = False
    for position in strategy.get_positions():
        symbol = position.asset.symbol
        if position.asset.asset_type != "stock" or position.quantity <= 0:
            continue
        price = strategy.get_last_price(symbol) if symbol in targets else None
        extra = position.quantity if symbol not in targets else int(position.quantity) - int(budget // price) if price else 0
        if extra > 0:
            strategy.submit_order(strategy.create_order(symbol, extra, "sell"))
            sold = True
    strategy.vars.rebalance_targets = list(targets)
    if not sold:
        buy_rebalance_targets(strategy, cash_buffer)


def buy_rebalance_targets(strategy: Strategy, cash_buffer: float = 0.02) -> None:
    """Buy the remembered targets. Each buy is a limit 2% above the last price and sized to fit
    in cash at that limit, so a jump at the open cannot overspend; an unfilled buy is tried again."""
    targets = getattr(strategy.vars, "rebalance_targets", None)
    if not targets:
        return
    if any(order.is_active() for order in strategy.get_orders()):
        strategy.cancel_open_orders()  # yesterday's order did not fill: place it again next run
        return
    budget = strategy.get_portfolio_value() * (1 - max(cash_buffer, 0.02)) / len(targets)
    cash, placed = strategy.get_cash(), False
    for symbol in targets:
        price = strategy.get_last_price(symbol)
        if not price:
            continue
        held = strategy.get_position(symbol)
        goal = int(budget // price)
        limit = round(price * 1.02, 2)
        quantity = min(goal - (int(held.quantity) if held else 0), int(cash // limit))
        if quantity > 0 and quantity >= goal * 0.05:  # a share or two short is close enough
            strategy.submit_order(strategy.create_order(symbol, quantity, "buy", limit_price=limit))
            cash -= quantity * limit
            placed = True
    if not placed:
        strategy.vars.rebalance_targets = None


if __name__ == "__main__":
    if IS_BACKTESTING:
        FundamentalsScreen.backtest(datasource_class=None, benchmark_asset="SPY")
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(FundamentalsScreen())
        trader.run_all()
