# ruff: noqa: E501, RUF012
"""Long and short on one symbol, with a loss limit per trade. Complete and tested: copy it whole, then change only `parameters`.

Direction: fast average above the slow average means long, below means short.
Risk: `max_loss_dollars` puts the stop where a full-size trade loses about that
much; `stop_pct` is a percent stop instead. The stop rests at the broker from the
entry fill. After a stop-out the bot waits for the next change of direction.
Size: `leverage` times the account, minus `headroom` so fees and price moves do
not get the order rejected for margin (at least 3%). Futures trade `quantity` contracts.
Perpetuals: `symbol` is the contract ("ETHUSDT"); to sit out funding times use
`templates/perpetual-trend.py` instead.
Selling part at a target and keeping a stop on the rest (any asset, long only):
save `templates/scale-out-runner.py` instead.

Limits: with leverage a fast move or a gap can lose more than the dollar stop.
Funding, liquidation and borrowing depend on the selected broker and data source.
Use the venue's actual contract, quote and settlement wallet; live leverage needs
an account that supports it. Native stops can be rejected: inspect broker errors.
"""
import math
from typing import Any
from lumibot.credentials import IS_BACKTESTING  # type: ignore[import-not-found]
from lumibot.entities import Asset  # type: ignore[import-not-found]
from lumibot.strategies import Strategy  # type: ignore[import-not-found]
ASSET_TYPES = {"stock": Asset.AssetType.STOCK, "cont_future": Asset.AssetType.CONT_FUTURE,
   "crypto": Asset.AssetType.CRYPTO, "crypto_future": Asset.AssetType.CRYPTO_FUTURE}
BAR_TEXT = {"day": "day", "hour": "60 minutes", "15 minutes": "15 minutes", "5 minutes": "5 minutes"}
class LongShortTrend(Strategy):
 parameters = {
  "symbol": "BTC",
  "asset_type": "crypto",
  "quote_symbol": None,
  "bar_size": "hour",
  "check_every": None,  # or "hour"
  "fast": 20, "slow": 50,
  "allow_short": True,
  "leverage": 1.0,
  "headroom": 0.10,
  "quantity": None,
  "max_loss_dollars": None,
  "stop_pct": None,
 }
 def initialize(self) -> None:
  p = self.get_parameters()
  if p["asset_type"] in {"crypto", "crypto_future"}:
   self.set_market("24/7")
  elif p["asset_type"] == "cont_future":
   self.set_market("us_futures")
  self.sleeptime = {"hour": "1H", "15 minutes": "15M"}.get(p["check_every"], "5M" if p["bar_size"] != "day" else "1D")
  self.vars.asset = Asset(p["symbol"], asset_type=ASSET_TYPES[p["asset_type"]])
  if p["asset_type"] == "crypto_future":
   self.vars.asset.leverage = p["leverage"]
   get_asset = getattr(self.broker, "get_asset", None)
   if callable(get_asset):
    self.vars.asset = get_asset(p["symbol"])
    self.vars.asset.leverage = p["leverage"]
  spec = getattr(self.vars.asset, "contract_spec", None)
  if p["asset_type"] == "crypto_future" and spec is None:
   source = getattr(self.broker, "data_source", None)
   get_spec = getattr(self.broker, "get_contract_spec", None) or getattr(source, "get_contract_spec", None)
   if callable(get_spec):
    spec = get_spec(self.vars.asset)
    self.vars.asset.contract_spec = spec
    self.vars.asset.multiplier = spec.contract_size
  currency = p["quote_symbol"] or (spec.quote if spec else "USD")
  self.vars.quote = (Asset(currency, asset_type=Asset.AssetType.FOREX if currency == "USD" else Asset.AssetType.CRYPTO)
      if p["asset_type"] in {"crypto", "crypto_future"} else None)
  self.vars.entered_direction = 0
  self.vars.entry_order = None
 def _direction(self) -> int:
  p = self.get_parameters()
  bars = self.get_historical_prices(self.vars.asset, p["slow"] + 5, BAR_TEXT[p["bar_size"]],
          quote=self.vars.quote)
  if bars is None or bars.df is None or len(bars.df) < p["slow"] + 2:
   return 0
  close = bars.df["close"].dropna()
  now = close.index[-1].__class__(self.get_datetime())
  last = close.index[-1]
  if (p["bar_size"] == "day" and last.floor("D") == now.floor("D")) or (p["bar_size"] == "hour" and (now - last).total_seconds() < 3600):
   close = close.iloc[:-1]
  fast = float(close.rolling(p["fast"]).mean().iloc[-1])
  slow = float(close.rolling(p["slow"]).mean().iloc[-1])
  if not (math.isfinite(fast) and math.isfinite(slow)) or fast == slow:
   return 0
  self.add_line(f"SMA {p['fast']}", fast, color="blue", asset=self.vars.asset)
  self.add_line(f"SMA {p['slow']}", slow, color="orange", asset=self.vars.asset)
  return 1 if fast > slow else -1
 def _entry_quantity(self, price: float) -> float:
  p = self.get_parameters()
  if p["quantity"] is not None:
   return float(p["quantity"])
  if p["asset_type"] == "cont_future":
   return 1.0
  equity = float(self.portfolio_value)
  spec = getattr(self.vars.asset, "contract_spec", None)
  if spec and self.quote_asset.symbol != spec.quote:
   conversion = price if self.quote_asset.symbol == spec.base else self.get_last_price(self.quote_asset, quote=self.vars.quote)
   if not conversion:
    return 0.0
   equity *= float(conversion)
  notional = equity * float(p["leverage"]) * (1 - max(float(p["headroom"]), 0.03))
  units = float(spec.quantity_for_notional(notional, price)) if spec else notional / price
  return math.floor(units * 10000) / 10000 if p["asset_type"] in {"crypto", "crypto_future"} else float(math.floor(units))
 def _stop_price(self, entry: float, held: float) -> float | None:
  p = self.get_parameters()
  if p["max_loss_dollars"] is not None:
   multiplier = float(getattr(self.vars.asset, "multiplier", 1) or 1)
   distance = float(p["max_loss_dollars"]) / (abs(held) * multiplier)
   spec = getattr(self.vars.asset, "contract_spec", None)
   if spec:
    distance = float(p["max_loss_dollars"]) / abs(float(spec.exposure(held, entry)["base"]))
  elif p["stop_pct"] is not None:
   distance = entry * float(p["stop_pct"])
  else:
   return None
  return round(entry - distance if held > 0 else entry + distance, 2)
 def on_trading_iteration(self) -> None:
  p = self.get_parameters()
  asset, quote = self.vars.asset, self.vars.quote
  direction = self._direction()
  position = self.get_position(asset)
  held = float(position.quantity) if position else 0.0
  active = [o for o in self.get_orders() if o.asset == asset and o.is_active()]
  stops = [o for o in active if o.order_type == "stop"]
  pending = self.vars.entry_order
  if pending is not None and pending.status not in {"error", "rejected", "canceled", "expired", "fill", "filled"}:
   return
  if any(o not in stops for o in active):
   return
  if held != 0 and direction != 0 and (held > 0) != (direction > 0):
   for order in stops:
    self.cancel_order(order)
   if any(order.is_active() for order in stops):
    return
   self.submit_order(self.create_order(asset, abs(held), "sell" if held > 0 else "buy", quote=quote,
            reduce_only=p["asset_type"] == "crypto_future"))
   return
  if held == 0:
   for order in stops:
    self.cancel_order(order)
   if direction and direction != self.vars.entered_direction:
    self.vars.entered_direction = 0
   if direction == 0 or direction == self.vars.entered_direction or (direction < 0 and not p["allow_short"]):
    return
   price = self.get_last_price(asset, quote=quote)
   if not price:
    return
   quantity = self._entry_quantity(float(price))
   if quantity <= 0:
    return
   order = self.create_order(asset, quantity, "buy" if direction > 0 else "sell", quote=quote)
   self.vars.entry_order = order
   self.submit_order(order)
   self.add_marker("Long" if direction > 0 else "Short", float(price), color="green" if direction > 0 else "red", symbol="arrow-up" if direction > 0 else "arrow-down", detail_text=f"SMA {p['fast']}/{p['slow']}", asset=asset)
   return
  if not stops:
   stop_price = self._stop_price(float(position.avg_fill_price), held)
   if stop_price is not None:
    self.submit_order(self.create_order(asset, abs(held), "sell" if held > 0 else "buy", quote=quote,
             stop_price=stop_price, order_type="stop",
             reduce_only=p["asset_type"] == "crypto_future"))
 def _protect_entry_fill(self, order: "Any", price: float, quantity: float) -> None:
  entry = self.vars.entry_order
  if entry is None or (order is not entry and order.identifier != entry.identifier):
   return
  direction = 1 if order.side == "buy" else -1
  self.vars.entered_direction = direction
  stop = self._stop_price(float(price), direction * float(order.quantity))
  if stop is not None:
   self.submit_order(self.create_order(self.vars.asset, quantity, "sell" if direction > 0 else "buy",
    quote=self.vars.quote, stop_price=stop, order_type="stop",
    reduce_only=self.get_parameters()["asset_type"] == "crypto_future"))
 def on_partially_filled_order(self, position: "Any", order: "Any", price: float,
        quantity: float, multiplier: float) -> None:
  self._protect_entry_fill(order, price, quantity)
 def on_filled_order(self, position: "Any", order: "Any", price: float,
      quantity: float, multiplier: float) -> None:
  self._protect_entry_fill(order, price, quantity)
if __name__ == "__main__":
 p = LongShortTrend.parameters
 symbol = p["quote_symbol"] or "USD"
 quote = Asset(symbol, asset_type=Asset.AssetType.FOREX if symbol == "USD" else Asset.AssetType.CRYPTO)
 if IS_BACKTESTING:
  LongShortTrend.backtest(datasource_class=None, quote_asset=quote, benchmark_asset=None)
 else:
  from lumibot.traders import Trader  # type: ignore[import-not-found]
  trader = Trader()
  trader.add_strategy(LongShortTrend(quote_asset=quote))
  trader.run_all()
