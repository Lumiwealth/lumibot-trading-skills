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

from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy


class FastLiveScanner(Strategy):
    parameters = {
        "basket": ["NVTS"],
        "min_value": 0.05,  # stock bid - strike - option mid must be above this to buy
        "hedge_shares": 100,  # shares shorted per call contract filled
        "cancel_seconds": 3,  # cancel an unfilled call order after this many seconds
        "max_hedge_tries": 2,  # sends of one hedge before giving up on it
        "scan_interval_seconds": 3.0,  # pace full scans cleanly under Schwab's 120 req/min cap (fill callbacks still fire immediately)
    }

    def initialize(self):
        self.sleeptime = "3S"  # ~83 req/min measured for 1 Schwab bot (use "6S" for 2 bots, "8S" for 3 bots; callbacks are instant)
        self._orders = {}  # order id -> live Order handle (process-local; never store Order in self.vars)
        self._last_scan_at = None
        self.vars.chains = {}  # "SYMBOL:date" -> option chain
        self.vars.entries = {}  # call order id -> {"symbol", "sent_at", "cancel_sent", "cancel_sent_at", "cancel_attempts"}
        self.vars.entry_owed = {}  # call order id -> total hedge shares owed from filled contracts
        self.vars.hedged = {}  # call order id -> shares already sent/hedged for it
        self.vars.hedge_for = {}  # hedge order id -> (call order id, symbol, shares)
        self.vars.tries = {}  # call order id -> hedge sends
        self.vars.skip = set()  # stocks whose hedge could not be placed

    # ------------------------------------------------------------------ loop
    def on_trading_iteration(self):
        now = self.get_datetime()
        if self.vars.entries:  # held orders only; no broker order-list read
            self._cancel_late_entries(now)
        if any(not rec["cancel_sent"] for rec in self.vars.entries.values()):
            return  # one live entry at a time; a canceled one waiting for the broker does not block
        self._scan(now)

    @staticmethod
    def _is_cancel_pending(order):
        raw = getattr(order, "status", None)
        status = str(getattr(raw, "value", raw) or "").strip().lower()
        return status in {"cancelling", "canceling", "pending_cancel"}

    def _cancel_late_entries(self, now):
        deadline = timedelta(seconds=self.parameters["cancel_seconds"])
        retry_wait = timedelta(seconds=0.15)
        for oid, rec in list(self.vars.entries.items()):
            order = self._orders.get(oid)
            if order is None or not order.is_active():
                del self.vars.entries[oid]  # fills are hedged in on_filled_order
                continue
            if rec["cancel_sent"] and not self._is_cancel_pending(order):
                attempts = int(rec.get("cancel_attempts", 1) or 1)
                last_cancel = rec.get("cancel_sent_at") or rec["sent_at"]
                if attempts < 3 and now - last_cancel >= retry_wait:
                    rec["cancel_sent"] = False
            if not rec["cancel_sent"] and now - rec["sent_at"] >= deadline:
                self.cancel_order(order)  # send the cancel; do not wait for the answer
                rec["cancel_sent"] = True
                rec["cancel_sent_at"] = now
                rec["cancel_attempts"] = int(rec.get("cancel_attempts", 0) or 0) + 1

    def _chain(self, stock, now):
        key = f"{stock.symbol}:{now.date()}"
        if key not in self.vars.chains:
            self.vars.chains[key] = self.get_chains(stock)
        return self.vars.chains[key]

    def _option_buy_side(self, option):
        """Use buy_to_close when already short this exact option contract; otherwise buy_to_open."""
        get_pos = getattr(self, "get_position", None)
        if not callable(get_pos):
            return "buy_to_open"
        try:
            try:
                pos = get_pos(option, broker_refresh=True, broker_refresh_ttl_seconds=2.0)
            except TypeError:
                pos = get_pos(option)
        except Exception:
            return "buy_to_open"
        qty = float(getattr(pos, "quantity", 0) or 0) if pos is not None else 0.0
        return "buy_to_close" if qty < 0 else "buy_to_open"

    def _stock_hedge_order(self, symbol, shares):
        """Sell existing long shares before shorting any remaining hedge balance.

        Pre-existing short stock (qty < 0) on a shared account never reduces owed shares.
        """
        get_pos = getattr(self, "get_position", None)
        long_qty = 0.0
        if callable(get_pos):
            try:
                pos = get_pos(Asset(symbol))
                long_qty = max(0.0, float(getattr(pos, "quantity", 0) or 0)) if pos is not None else 0.0
            except Exception:
                long_qty = 0.0
        if long_qty > 0:
            return min(shares, long_qty), "sell"
        return shares, "sell_short"

    def _scan(self, now):
        p = self.parameters
        scan_interval = float(p.get("scan_interval_seconds", 0.0) or 0.0)
        if scan_interval > 0 and self._last_scan_at is not None:
            if (now - self._last_scan_at).total_seconds() < scan_interval:
                return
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
            if not chain:
                continue
            expirations = chain.expirations("CALL")
            if not expirations:
                continue
            expiry = expirations[0]
            for strike in chain.strikes(expiry, "CALL"):
                if strike < bid:
                    option = Asset(stock.symbol, asset_type="option", expiration=expiry, strike=strike, right="CALL")
                    candidates.append((stock.symbol, bid, strike, option))
        self._last_scan_at = now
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
            entry_side = self._option_buy_side(option)
            order = self.create_order(option, 1, entry_side, order_type="limit",
                                      limit_price=round(mid, 2), time_in_force="day")
            self.submit_order(order)
            self._orders[order.identifier] = order
            self.vars.entries[order.identifier] = {"symbol": symbol, "sent_at": now,
                                                   "cancel_sent": False, "cancel_sent_at": None,
                                                   "cancel_attempts": 0}
            return

    # ---------------------------------------------------------------- hedges
    def _send_hedge(self, call_id, symbol, shares):
        hedge_qty, hedge_side = self._stock_hedge_order(symbol, shares)
        hedge = self.create_order(Asset(symbol), hedge_qty, hedge_side, order_type="market", time_in_force="day")
        self.vars.hedged[call_id] = self.vars.hedged.get(call_id, 0) + hedge_qty
        self.vars.tries[call_id] = self.vars.tries.get(call_id, 0) + 1
        self.vars.hedge_for[hedge.identifier] = (call_id, symbol, hedge_qty)
        self.submit_order(hedge)

    def _hedge_fill(self, order, quantity):
        if order.identifier in self.vars.hedge_for:
            call_id, symbol, _ = self.vars.hedge_for[order.identifier]
            if order.is_filled():
                self.vars.hedge_for.pop(order.identifier, None)
                remaining = self.vars.entry_owed.get(call_id, 0.0) - self.vars.hedged.get(call_id, 0.0)
                if remaining > 0:
                    self._send_hedge(call_id, symbol, remaining)
            return
        if order.side not in {"buy_to_open", "buy_to_close"}:
            return
        filled = float(getattr(order, "filled_quantity", 0) or 0) or float(quantity or 0)
        owed_total = max(self.vars.entry_owed.get(order.identifier, 0.0), filled * self.parameters["hedge_shares"])
        self.vars.entry_owed[order.identifier] = owed_total
        owed = owed_total - self.vars.hedged.get(order.identifier, 0)
        if owed > 0:
            self._send_hedge(order.identifier, order.asset.symbol, owed)

    def on_filled_order(self, position, order, price, quantity, multiplier):
        self._hedge_fill(order, quantity)

    def on_partially_filled_order(self, position, order, price, quantity, multiplier):
        self._hedge_fill(order, quantity)

    def on_canceled_order(self, order):
        self.vars.entries.pop(order.identifier, None)

    def on_error_order(self, order, error=None):
        if order.side in {"buy_to_open", "buy_to_close"}:
            self.vars.entries.pop(order.identifier, None)  # a refused call frees the stock
            return
        if order.side not in {"sell_short", "sell"} or order.identifier not in self.vars.hedge_for:
            return
        call_id, symbol, shares = self.vars.hedge_for.pop(order.identifier)
        self.vars.hedged[call_id] = self.vars.hedged.get(call_id, 0) - shares
        if self.vars.tries.get(call_id, 0) < self.parameters["max_hedge_tries"]:
            self._send_hedge(call_id, symbol, shares)
            return
        # Retries used up: do not hold the call unhedged. Sell it back and skip this stock.
        self.log_message(f"hedge for {symbol} refused {self.vars.tries[call_id]} times: {error}")
        self.vars.skip.add(symbol)
        call = self._orders.get(call_id)
        if call is not None:
            self.submit_order(self.create_order(call.asset, call.quantity, "sell_to_close",
                                                order_type="market", time_in_force="day"))


if __name__ == "__main__":
    if IS_BACKTESTING:
        trading_fee_options = TradingFee(per_contract_fee=0.65)
        trading_fee_stocks = TradingFee(percent_fee=0.001)
        FastLiveScanner.backtest(
            datasource_class=None,
            benchmark_asset=Asset("SPY", Asset.AssetType.STOCK),
            buy_trading_fees=[trading_fee_options, trading_fee_stocks],
            sell_trading_fees=[trading_fee_options, trading_fee_stocks],
            quote_asset=Asset("USD", Asset.AssetType.FOREX),
            budget=100000,
        )
    else:
        from lumibot.traders import Trader

        trader = Trader()
        trader.add_strategy(FastLiveScanner())
        trader.run_all()
