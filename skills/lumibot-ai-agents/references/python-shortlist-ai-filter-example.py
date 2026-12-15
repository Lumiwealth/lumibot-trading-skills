"""Python shortlist, then one AI judgment step. Copy and adapt.

Use when a request mixes a step code can calculate (rank, scan, filter by a
number) with a step that needs reading or judgment (news, filings, "skip the
bad ones"). Python does the calculable step over the whole universe. The AI
step is called once and sees only the shortlist, never the universe. Python
then trades what the AI did not reject. The AI agent never trades.

Save sp500_universe.py beside this file with
create_file(sourceResourceKey="strategy-building-core:references/sp500_universe.py").
Keep the adapted file concise (~100 to 130 lines): do not add unrequested
add_ohlc / add_line / add_marker plotting loops over the screened universe.
"""
import math

from lumibot.entities import Asset  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

from sp500_universe import SP500

NEWS_VERDICT = {
    "type": "object",
    "properties": {
        "skip": {"type": "array", "items": {"type": "string"},
                 "description": "Tickers with clearly bad news today. Empty when none."},
        "reasons": {"type": "object", "additionalProperties": {"type": "string"}},
    },
    "required": ["skip"],
}


class ShortlistThenAiFilter(Strategy):
    parameters = {"universe": SP500, "top": 5, "lookback": 60}

    def initialize(self) -> None:
        self.set_market("NYSE")
        self.sleeptime = "1D"
        self.agents.create(
            name="news_reader",
            system_prompt=(
                "You read today's news for a short list of stocks. Name the tickers that have clearly bad "
                "news (fraud, a profit warning, a failed product, a lawsuit that threatens the business). "
                "Everything else is fine to hold. You never place trades."
            ),
            allow_trading=False,
        )

    def _strength(self) -> dict:
        p = self.get_parameters()
        assets = [Asset(symbol) for symbol in p["universe"]]
        try:
            found = self.get_historical_prices_for_assets(assets, p["lookback"] + 5, "day")
        except Exception as error:
            self.log_message(f"History request failed, skipping today: {error}")
            return {}
        today = self.get_datetime().date()
        scores = {}
        for asset, bars in (found or {}).items():
            frame = getattr(bars, "df", None)
            if frame is None or frame.empty or "close" not in frame.columns:
                continue
            close = frame.loc[frame.index.date < today, "close"].dropna()
            if len(close) < p["lookback"] + 1 or float(close.iloc[-p["lookback"] - 1]) <= 0:
                continue
            scores[asset.symbol] = float(close.iloc[-1]) / float(close.iloc[-p["lookback"] - 1]) - 1
        return scores

    def on_trading_iteration(self) -> None:
        p = self.get_parameters()
        scores = self._strength()
        if not scores:
            return
        strongest = sorted(scores, key=lambda symbol: scores[symbol], reverse=True)[: p["top"]]
        result = self.agents["news_reader"].run(
            task_prompt="Read today's news on these stocks and list the ones to skip.",
            context={"stocks": strongest},
            output_schema=NEWS_VERDICT,
        )
        verdict = result.parsed if isinstance(result.parsed, dict) else None
        if verdict is None:
            self.log_message("The news check gave no usable answer; buying nothing new today.")
            return
        skip = {str(symbol).upper() for symbol in verdict.get("skip", [])}
        keep = [symbol for symbol in strongest if symbol not in skip]
        self._hold(keep, p["top"])

    def _hold(self, keep: list, slots: int) -> None:
        held = {pos.asset.symbol: float(pos.quantity) for pos in self.get_positions()
                if pos.asset.asset_type == Asset.AssetType.STOCK and float(pos.quantity) > 0}
        if any(order.is_active() for order in self.get_orders()):
            return
        for symbol, quantity in held.items():
            if symbol not in keep:
                self.submit_order(self.create_order(symbol, quantity, "sell"))
        budget = float(self.portfolio_value) / slots
        candidates = [Asset(symbol) for symbol in keep if symbol not in held]
        quotes = self.get_quotes(candidates) if candidates else {}
        for asset in candidates:
            quote = quotes.get(asset)
            price = (quote.price or quote.mid_price) if quote is not None else None
            if not price or price <= 0:
                continue
            quantity = math.floor(min(budget, float(self.cash)) / (float(price) * 1.01))
            if quantity > 0:
                self.submit_order(self.create_order(asset, quantity, "buy"))


if __name__ == "__main__":
    from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
    from lumibot.traders import Trader  # type: ignore[import-not-found]
    if IS_BACKTESTING:
        ShortlistThenAiFilter.backtest(datasource_class=None, benchmark_asset="SPY")
    else:
        trader = Trader()
        trader.add_strategy(ShortlistThenAiFilter())
        trader.run_all()
