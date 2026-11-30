"""Fast live bot: a scanner that does the least broker work per pass and hedges at the fill.

Use this shape when a live bot is "too slow", "takes forever to get through the list"
or "takes too long to hedge". Every rule below is one speed fix; the trading rules
(which contract, value threshold, sizes, cancel timer) stay the customer's own.

- Quotes: one self.get_quotes([...]) for every stock in the pass, then one for every
  candidate option. Never self.get_quote(asset) per symbol inside the scan loop.
- Option chains: read once per stock per day (chains change about once a day), kept
  in self.vars.chains. Never self.get_chains(...) on every pass.
- Hedge: sent in on_filled_order, the moment the broker reports the fill, sized from
  what really filled. The pass never waits a full sleeptime to hedge.
- Orders: the bot keeps the orders it sent. It reads nothing from the broker's order
  list, and works on held orders only while one is open.
- Refusals: on_error_order handles every refused order. A refused hedge is sent again
  a limited number of times (max_hedge_tries), then the call is sold back and that
  stock is skipped. A refused entry just frees the stock.
- No sleeps in the scan: sleeptime spaces passes out; sleeping per stock only makes
  each pass longer and delays fills and cancel deadlines.

Proof: tests/test_fast_order_defect_hints.py (zero saved-code findings) and
tests/test_fast_scanner_speed_journeys.py (runs on the native Schwab replay).
All names and numbers here are made up.
"""

from datetime import timedelta

from lumibot.entities import Asset
from lumibot.strategies.strategy import Strategy


class FastLiveScanner(Strategy):
    parameters = {
        "basket": ["NVTS"],
        "min_value": 0.05,  # stock bid - strike - option mid must be above this to buy
        "hedge_shares": 100,  # shares shorted per call contract filled
        "cancel_seconds": 3,  # cancel an unfilled call order after this many seconds
        "max_hedge_tries": 2,  # sends of one hedge before giving up on it
    }

    def initialize(self):
        self.sleeptime = "1S"
        self.vars.chains = {}  # "SYMBOL:date" -> option chain
        self.vars.entries = {}  # call order id -> {"order", "symbol", "sent_at", "cancel_sent"}
        self.vars.hedged = {}  # call order id -> short shares sent for it
        self.vars.hedge_for = {}  # hedge order id -> (call order id, shares)
        self.vars.tries = {}  # call order id -> hedge sends
        self.vars.calls = {}  # call order id -> call order (kept to sell it back)
        self.vars.skip = set()  # stocks whose hedge could not be placed

    # ------------------------------------------------------------------ loop
    def on_trading_iteration(self):
        now = self.get_datetime()
        if self.vars.entries:  # held orders only; no broker order-list read
            self._cancel_late_entries(now)
        if any(not rec["cancel_sent"] for rec in self.vars.entries.values()):
            return  # one live entry at a time; a canceled one waiting for the broker does not block
        self._scan(now)

    def _cancel_late_entries(self, now):
        deadline = timedelta(seconds=self.parameters["cancel_seconds"])
        for oid, rec in list(self.vars.entries.items()):
            if not rec["order"].is_active():
                del self.vars.entries[oid]  # fills are hedged in on_filled_order
            elif not rec["cancel_sent"] and now - rec["sent_at"] >= deadline:
                self.cancel_order(rec["order"])  # send the cancel; do not wait for the answer
                rec["cancel_sent"] = True

    def _chain(self, stock, now):
        key = f"{stock.symbol}:{now.date()}"
        if key not in self.vars.chains:
            self.vars.chains[key] = self.get_chains(stock)
        return self.vars.chains[key]

    def _scan(self, now):
        p = self.parameters
        busy = {rec["symbol"] for rec in self.vars.entries.values()}
        stocks = [Asset(s) for s in p["basket"] if s not in self.vars.skip and s not in busy]
        if not stocks:
            return
        stock_quotes = self.get_quotes(stocks)  # one request for every stock in the pass
        candidates = []
        for stock in stocks:
            bid = getattr(stock_quotes.get(stock), "bid", None)
            if bid is None:
                continue
            chain = self._chain(stock, now)
            expiry = chain.expirations("CALL")[0]
            for strike in chain.strikes(expiry, "CALL"):
                if strike < bid:
                    option = Asset(stock.symbol, asset_type="option", expiration=expiry, strike=strike, right="CALL")
                    candidates.append((stock.symbol, bid, strike, option))
        if not candidates:
            return
        option_quotes = self.get_quotes([c[3] for c in candidates])  # one request for every candidate call
        for symbol, bid, strike, option in candidates:
            quote = option_quotes.get(option)
            if quote is None or quote.bid is None or quote.ask is None:
                continue
            mid = (quote.bid + quote.ask) / 2
            if bid - strike - mid <= p["min_value"]:
                continue
            order = self.create_order(option, 1, "buy_to_open", order_type="limit",
                                      limit_price=round(mid, 2), time_in_force="day")
            self.submit_order(order)
            self.vars.entries[order.identifier] = {"order": order, "symbol": symbol, "sent_at": now,
                                                   "cancel_sent": False}
            self.vars.calls[order.identifier] = order
            return

    # ---------------------------------------------------------------- hedges
    def _send_hedge(self, call_id, symbol, shares):
        hedge = self.create_order(Asset(symbol), shares, "sell_short", order_type="market", time_in_force="day")
        self.vars.hedged[call_id] = self.vars.hedged.get(call_id, 0) + shares
        self.vars.tries[call_id] = self.vars.tries.get(call_id, 0) + 1
        self.vars.hedge_for[hedge.identifier] = (call_id, shares)
        self.submit_order(hedge)

    def _hedge_fill(self, order, quantity):
        if order.side != "buy_to_open":
            return
        filled = float(getattr(order, "filled_quantity", 0) or 0) or float(quantity or 0)
        owed = filled * self.parameters["hedge_shares"] - self.vars.hedged.get(order.identifier, 0)
        if owed > 0:
            self._send_hedge(order.identifier, order.asset.symbol, owed)

    def on_filled_order(self, position, order, price, quantity, multiplier):
        self._hedge_fill(order, quantity)

    def on_partially_filled_order(self, position, order, price, quantity, multiplier):
        self._hedge_fill(order, quantity)

    def on_canceled_order(self, order):
        self.vars.entries.pop(order.identifier, None)

    def on_error_order(self, order, error=None):
        if order.side == "buy_to_open":
            self.vars.entries.pop(order.identifier, None)  # a refused call frees the stock
            return
        if order.side != "sell_short" or order.identifier not in self.vars.hedge_for:
            return
        call_id, shares = self.vars.hedge_for.pop(order.identifier)
        self.vars.hedged[call_id] = self.vars.hedged.get(call_id, 0) - shares
        if self.vars.tries.get(call_id, 0) < self.parameters["max_hedge_tries"]:
            self._send_hedge(call_id, order.asset.symbol, shares)
            return
        # Retries used up: do not hold the call unhedged. Sell it back and skip this stock.
        self.log_message(f"hedge for {order.asset.symbol} refused {self.vars.tries[call_id]} times: {error}")
        self.vars.skip.add(order.asset.symbol)
        call = self.vars.calls.get(call_id)
        if call is not None:
            self.submit_order(self.create_order(call.asset, call.quantity, "sell_to_close",
                                                order_type="market", time_in_force="day"))


if __name__ == "__main__":
    from lumibot.traders import Trader

    trader = Trader()
    trader.add_strategy(FastLiveScanner())
    trader.run_all()
