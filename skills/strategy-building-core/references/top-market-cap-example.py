# ruff: noqa: E501, RUF012
"""Hold the biggest companies by market cap. Complete: copy it whole, then change only `parameters`.

"Buy the top 5 companies and rebalance every month." Market cap comes from
LumiBot (`self.fundamentals`): shares outstanding from the latest SEC filing that
was public on that date times that day's price, so a backtest never sees a later
filing. Never type share counts or market caps into the code: they go stale and
make the backtest look into the future.

`pick_top` is the number the customer asked for; keep it in `parameters` so
other counts can be tried without editing code. A company with no filing or no
price yet is left out, never counted as zero. `universe` is the list ranked from.
Keep the default for "the S&P 500" or "the biggest companies": it is 60 of the
largest S&P 500 companies and holds every company that was in the top 10 by market
cap in any month from November 2016 to November 2026 (checked against a ranking of
all 500 members), so for a count up to 10 the picks are the same and a test loads
60 stocks instead of 500. Rank all 500 only when the person asks for more than 10
or for a test that starts before 2016.

Limits: it ranks 60 of the largest S&P 500 companies, a list that holds every
company that reached the top 10 by market cap in the last ten years, so the picks
match a ranking of all 500; the list is today's index members, so a company that
left the index is not in it; holdings are equal weight and it rebalances once a
month; market cap is shares from the latest SEC filing public on that date times
that day's price.

Backtest notes: Keep the data source this conversation already uses: do not
switch to the person's broker prices unless they ask for them. To compare several counts (for example top 1, 2, 3, 5 and 10),
call `start_parameter_experiment` once on this revision with parameter `pick_top`
and every count asked, the saved one included, over the window above: that starts
all the runs at the same time. Do not also call `start_backtest` and do not check
status: tell the person the runs are going and what each one holds, and end the
turn. BotSpot wakes you when all have finished; then show the comparison.
"""
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]


class TopMarketCap(Strategy):
    parameters = {
        "universe": ["AAPL", "MSFT", "NVDA", "GOOGL", "AMZN", "META", "BRK.B", "AVGO", "TSLA", "LLY",
                     "JPM", "WMT", "V", "XOM", "UNH", "MA", "ORCL", "COST", "PG", "JNJ",
                     "BAC", "WFC", "GE", "MU", "HD", "CVX", "KO", "PEP", "MRK", "ABBV",
                     "PFE", "T", "VZ", "INTC", "CSCO", "NFLX", "DIS", "C", "CMCSA", "AMD",
                     "PLTR", "CRM", "ADBE", "TMO", "ABT", "MCD", "IBM", "GS", "MS", "PM",
                     "QCOM", "TXN", "AMGN", "CAT", "RTX", "LIN", "ACN", "NKE", "UPS", "BA"],
        "pick_top": 5,  # how many of the biggest to hold
        "rebalance": "month",  # "week" or "month"
        "cash_buffer": 0.02,  # share kept in cash so fees and price moves fit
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

        table = self.fundamentals.get_metrics_table(p["universe"], ["market_cap"])
        table = table.dropna(subset=["market_cap"])
        if "cik" in table.columns:  # two tickers of one company (share classes): keep the first listed
            table = table.drop_duplicates("cik")
        targets = list(table["market_cap"].astype(float).nlargest(int(p["pick_top"])).index)
        if not targets:
            self.log_message("No company has a market cap yet (no filing or no price). Holding.")
            return
        self.log_message(f"Biggest by market cap: {targets}")
        rebalance_equal_weight(self, targets, float(p["cash_buffer"]))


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
        TopMarketCap.backtest(datasource_class=None, benchmark_asset="SPY")
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(TopMarketCap())
        trader.run_all()
