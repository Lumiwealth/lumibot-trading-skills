"""Backtest on the customer's own uploaded price files (data/<SYMBOL>_1m.csv).

Copy this when a customer uploads CSV price files and wants the backtest to use them.
Keep their trading rules in on_trading_iteration exactly as they asked; only the data
loader below is new. Before the backtest, set the data provider to the Custom Provider
(the strategy supplies its own data). Live runs ignore the files and use broker data.

The loader accepts close-only files (time, close) or full bars (open, high, low, close,
volume). Times are read as UTC unless the column already carries a timezone; say which in
the reply. Backtest dates come from the files unless the run sets BACKTESTING_START/END.
"""
import os
from datetime import datetime, time
from pathlib import Path

import pandas as pd  # type: ignore[import-untyped]

from lumibot.backtesting import PandasDataBacktesting  # type: ignore[import-not-found]
from lumibot.entities import Asset, Data  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]

IS_BACKTESTING = os.environ.get("IS_BACKTESTING", "").lower() in ("1", "true", "yes")
DATA_DIR = Path(__file__).resolve().parent / "data"


class OwnFilesBot(Strategy):
    parameters = {"symbols": ["AAA", "BBB"], "order_dollars": 1000, "average_bars": 20,
                  "flat_at": "15:55"}

    def initialize(self) -> None:
        self.sleeptime = "1M"

    def on_trading_iteration(self) -> None:
        params = self.get_parameters()
        hour, minute = (int(part) for part in params["flat_at"].split(":"))
        if self.get_datetime().time() >= time(hour, minute):
            for position in self.get_positions():
                if position.asset.asset_type == "stock" and position.quantity > 0:
                    self.submit_order(self.create_order(position.asset, position.quantity, "sell"))
            return
        for symbol in params["symbols"]:
            bars = self.get_historical_prices(symbol, params["average_bars"] + 1, "minute")
            if bars is None or bars.df is None or len(bars.df) <= params["average_bars"]:
                continue
            closes = bars.df["close"]
            if self.get_position(symbol) is None and closes.iloc[-1] > closes.iloc[:-1].mean():
                quantity = int(params["order_dollars"] // closes.iloc[-1])
                if quantity > 0:
                    self.submit_order(self.create_order(symbol, quantity, "buy"))


def uploaded_minutes(symbol: str) -> Data:
    """One uploaded file as LumiBot minute bars."""
    frame = pd.read_csv(DATA_DIR / f"{symbol}_1m.csv")
    frame.columns = [str(column).strip().lower() for column in frame.columns]
    stamp = next(c for c in ("time", "datetime", "date", "timestamp") if c in frame.columns)
    index = pd.to_datetime(frame[stamp])
    index = index.dt.tz_localize("UTC") if index.dt.tz is None else index
    close = frame["close"].astype(float).to_numpy()
    bars = pd.DataFrame({
        "open": frame["open"].astype(float).to_numpy() if "open" in frame else close,
        "high": frame["high"].astype(float).to_numpy() if "high" in frame else close,
        "low": frame["low"].astype(float).to_numpy() if "low" in frame else close,
        "close": close,
        "volume": frame["volume"].astype(float).to_numpy() if "volume" in frame else 0.0,
    }, index=pd.DatetimeIndex(index)).sort_index()
    return Data(Asset(symbol), bars, timestep="minute")


if __name__ == "__main__":
    if IS_BACKTESTING:
        data = {Asset(s): uploaded_minutes(s) for s in OwnFilesBot.parameters["symbols"]}  # type: ignore[attr-defined]
        first = min(d.df.index[0] for d in data.values()).to_pydatetime()
        last = max(d.df.index[-1] for d in data.values()).to_pydatetime()
        start = datetime.fromisoformat(os.environ["BACKTESTING_START"]) if os.environ.get("BACKTESTING_START") else first
        end = datetime.fromisoformat(os.environ["BACKTESTING_END"]) if os.environ.get("BACKTESTING_END") else last
        OwnFilesBot.backtest(PandasDataBacktesting, start, end, pandas_data=data, benchmark_asset=None)
    else:
        from lumibot.traders import Trader  # type: ignore[import-not-found]
        trader = Trader()
        trader.add_strategy(OwnFilesBot())
        trader.run_all()
