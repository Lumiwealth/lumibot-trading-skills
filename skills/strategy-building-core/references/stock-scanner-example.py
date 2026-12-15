# ruff: noqa: E501, RUF012
"""Stock scanner over the S&P 500. Complete and tested: copy it whole, then change only `parameters`.

Also save `strategy-building-core:references/sp500_universe.py` next to it as
`sp500_universe.py` with `create_file(sourceResourceKey=...)`; this file imports it.

Once a day, on finished daily bars only, a stock qualifies when its close is
above its `trend_days` average (and its `exit_days` average when that is set)
and, when `volume_ratio` is set, its recent volume is that many times its usual
volume. The bot holds the `max_positions` strongest, an equal share of the
account each, and sells a holding that closes back below its average.
It reads price and volume only: no earnings, valuation, ratings or news. The
list is today's S&P 500, so older backtests carry some survivorship bias. Say both.
"""
import math

from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]
from sp500_universe import SP500


class StockScanner(Strategy):
    parameters = {
        "universe": None,  # None = the S&P 500; or the customer's own list of symbols
        "max_positions": 5,
        "trend_days": 200,  # must be above this average to qualify
        "exit_days": 50,  # also above this one, and sold when it closes below it; None = use trend_days only
        "volume_ratio": 1.2,  # recent volume at least this many times usual; None = no volume rule
        "recent_volume_days": 5,
        "base_volume_days": 50,
        "cash_buffer": 0.10,
    }

    def initialize(self) -> None:
        self.set_market("NYSE")
        self.sleeptime = "1D"

    def _daily_bars(self, symbols: list, length: int) -> dict:
        """One batched request for every symbol; a stock with no data is skipped."""
        try:
            found = self.get_historical_prices_for_assets([Asset(s) for s in symbols], length, "day")
        except Exception as error:  # a failed batch skips today rather than trading blind
            self.log_message(f"History request failed, skipping today: {error}")
            return {}
        frames = {}
        for asset, bars in (found or {}).items():
            frame = getattr(bars, "df", None)
            if frame is None or frame.empty or not {"close", "volume"} <= set(frame.columns):
                continue
            frames[asset.symbol if hasattr(asset, "symbol") else str(asset)] = frame.dropna(subset=["close", "volume"])
        return frames

    def on_trading_iteration(self) -> None:
        if any(order.is_active() for order in self.get_orders()):
            return
        p = self.get_parameters()
        trend, recent, base = p["trend_days"], p["recent_volume_days"], p["base_volume_days"]
        exit_days = p["exit_days"] or trend
        frames = self._daily_bars(list(p["universe"] or SP500), max(trend, recent + base) + 5)

        stats = {}
        for symbol, frame in frames.items():
            if len(frame) < max(trend, recent + base):
                continue  # not enough history to judge this stock
            close = float(frame["close"].iloc[-1])
            average = float(frame["close"].iloc[-trend:].mean())
            exit_average = float(frame["close"].iloc[-exit_days:].mean())
            recent_volume = float(frame["volume"].iloc[-recent:].mean())
            base_volume = float(frame["volume"].iloc[-(recent + base):-recent].mean())
            if not (close > 0 and average > 0 and exit_average > 0 and base_volume > 0):
                continue
            stats[symbol] = {
                "close": close,
                "above": min(close / average, close / exit_average) - 1,  # how far above its averages
                "volume_ok": p["volume_ratio"] is None or recent_volume / base_volume >= p["volume_ratio"],
            }

        held = {pos.asset.symbol: pos for pos in self.get_positions()
                if pos.asset.asset_type == Asset.AssetType.STOCK and float(pos.quantity) > 0}
        sold = False
        for symbol, position in held.items():
            info = stats.get(symbol)
            if info is not None and info["above"] < 0:
                self.submit_order(self.create_order(position.asset, position.quantity, "sell"))
                self.log_message(f"Sell {symbol}: closed back below its average.")
                sold = True
        if sold:
            return  # wait for sells to fill before spending their proceeds
        keep = [s for s in held if s not in stats or stats[s]["above"] >= 0]

        qualifiers = sorted(
            (s for s, info in stats.items() if info["above"] > 0 and info["volume_ok"] and s not in held),
            key=lambda s: stats[s]["above"], reverse=True)
        open_slots = p["max_positions"] - len(keep)
        if open_slots <= 0 or not qualifiers:
            return
        # The money is split across the holdings: one equal share each, never all into the first pick.
        slot_value = float(self.get_portfolio_value()) * (1 - p["cash_buffer"]) / p["max_positions"]
        cash = float(self.get_cash()) * (1 - p["cash_buffer"])
        for symbol in qualifiers[:open_slots]:
            live_price = self.get_last_price(Asset(symbol))
            unit_price = max(stats[symbol]["close"], float(live_price)) if live_price and float(live_price) > 0 else stats[symbol]["close"]
            quantity = math.floor(min(slot_value, cash) / unit_price)
            if quantity <= 0:
                break
            cash -= quantity * unit_price
            self.submit_order(self.create_order(Asset(symbol), quantity, "buy"))
            self.log_message(f"Buy {symbol}: {stats[symbol]['above']:.1%} above its averages.")


if __name__ == "__main__":
    if IS_BACKTESTING:
        StockScanner.backtest(datasource_class=None, benchmark_asset="SPY")
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(StockScanner())
        trader.run_all()
