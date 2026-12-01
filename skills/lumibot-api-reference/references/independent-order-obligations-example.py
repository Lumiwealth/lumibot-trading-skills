"""Tested pattern: a fast option scanner that hedges every filled call with shares.

Use when a bot buys an option and hedges it with stock, and the person asks any of:
"fix my bot", "is my bot ok", "make it faster", "it over-hedged / under-hedged",
"cancel after N seconds and move on", "a refused hedge stopped the bot",
"hedge only what really filled", "my bot restarted and left a call unhedged".

What it guarantees (proven on the native LumiBot Schwab replay, recorded broker answers):
1. Hedge shares = contracts really filled x shares per contract, minus shares already
   filled on this stock's hedges. Partial fills, fills that arrive after a cancel and
   repeated fill reports can never over-hedge or under-hedge.
2. The hedge is sent from the fill callback at once, not on the next scan pass.
3. One hedge order per stock at a time. If a late fill on an older hedge means the open
   hedge now covers too much, the open hedge is canceled and only the rest is sent.
4. An unfilled entry is canceled after cancel_seconds and the scan moves on; only that
   stock waits for the broker's answer, a late fill on it is still hedged.
5. A refused hedge (broker rejection) is retried at most hedge_retries times for that stock,
   with the broker's reason logged; then the unhedged calls are sold back, that stock is
   blocked and the owner is told.
   Other stocks keep trading.
6. Every quote in a pass is one request (get_quotes for the basket, one for the calls).
7. All state is plain data in self.vars (order ids and numbers, no Order objects), so after a
   restart that restores self.vars the bot reads each recorded order once by id and hedges
   only what it recorded.

Adapt: the entry rule in _pick_entry (the bot's own scan and price rules, and its own entry limits
such as a daily cap or a trading window: return None to skip), the basket (the bot's own symbol
list) and the numbers in parameters (with methods, new setting names are allowed). Keep the record
shape and every helper below unchanged.
"""
import threading
import time

from lumibot.components.options_helper import OptionsHelper
from lumibot.entities import Asset
from lumibot.strategies.strategy import Strategy


class HedgedOptionScanner(Strategy):
    parameters = {
        "basket": ["NVTS"],
        "min_value": 0.05,      # entry rule: stock bid - strike - call mid must beat this
        "cancel_seconds": 3,    # cancel an unfilled entry after this many seconds
        "hedge_shares": 100,    # shares per call contract
        "cooldown_minutes": 3,  # do not retry the same contract for this long after a cancel
        "hedge_retries": 1,     # extra tries after an explicit broker refusal
    }

    def initialize(self):
        self.sleeptime = "1S"
        self._lock = threading.RLock()
        self._orders = {}  # order id -> live Order object (not persisted)
        self._chains = {}  # "SYMBOL:date" -> option chain; chains change about once a day
        # Customer entry rules commonly pick the expiration with it; keep it available to _pick_entry.
        self.options_helper = OptionsHelper(self)
        # Plain-data records (persist across a restart when self.vars is restored).
        # entries: id -> {"symbol","key","sent_at","cancel_sent","filled","done"}
        # hedges:  symbol -> {"owed_contracts", "fills": {hedge id: shares}, "open": id or None,
        #                     "open_qty", "cancel_sent", "refusals", "blocked"}
        for name, default in (("entries", {}), ("hedges", {}), ("rest_until", {})):
            if not isinstance(self.vars.get(name), dict):
                setattr(self.vars, name, default)
        if not isinstance(self.vars.get("trading_halted"), bool):
            self.vars.trading_halted = False
        self._rehydrated = False

    # ------------------------------------------------------------------ loop
    def on_trading_iteration(self):
        with self._lock:
            self._rehydrate_once()
            self._track_entries()
            for symbol in list(self.vars.hedges):
                self._reconcile_hedge(symbol)
            if getattr(self.vars, "trading_halted", False):
                return  # account-level block (e.g. account cannot short): stop opening new calls
            if any(not rec["cancel_sent"] and not rec["done"] for rec in self.vars.entries.values()):
                return  # one live entry at a time; a canceled-but-unconfirmed one does not block
        self._scan()

    def _scan(self):
        p = self.parameters
        now = time.time()
        with self._lock:
            busy = {r["symbol"] for r in self.vars.entries.values() if not r["done"]}
            busy |= {s for s, h in self.vars.hedges.items() if h["blocked"] or h["open"] or self._owed(s) > 0}
        symbols = [s for s in p["basket"] if s not in busy]
        if not symbols:
            return
        stocks = {s: Asset(s) for s in symbols}
        stock_quotes = self.get_quotes(list(stocks.values()))  # one request for the whole basket
        choice = self._pick_entry(stocks, stock_quotes, now)  # now = time.time() seconds
        if choice is None:
            return
        symbol, key, option, limit_price = choice
        order = self.create_order(option, 1, "buy_to_open", order_type="limit",
                                  limit_price=limit_price, time_in_force="day")
        with self._lock:
            self.submit_order(order)
            self._orders[order.identifier] = order
            self.vars.entries[order.identifier] = {"symbol": symbol, "key": key, "sent_at": time.time(),
                                                   "cancel_sent": False, "filled": 0.0, "done": False}

    def _pick_entry(self, stocks, stock_quotes, now_seconds):
        """The bot's own entry rule. Returns (symbol, key, option asset, limit price) or None.

        now_seconds is time.time() (a float, compared with rest_until); for dates use
        self.get_datetime(). Read each chain with self._chain(stock) (one read a day).
        """
        p = self.parameters
        candidates = []
        for symbol, stock in stocks.items():
            bid = getattr(stock_quotes.get(stock), "bid", None)
            if bid is None:
                continue
            chains = self._chain(stock)
            expiry = chains.expirations("CALL")[0]
            for strike in chains.strikes(expiry, "CALL"):
                key = f"{symbol}:{strike}"
                if strike < bid and self.vars.rest_until.get(key, 0) <= now_seconds:
                    candidates.append((symbol, key, bid, Asset(symbol, asset_type="option",
                                       expiration=expiry, strike=strike, right="CALL")))
        quotes = self.get_quotes([c[3] for c in candidates]) if candidates else {}  # one request
        for symbol, key, bid, option in candidates:
            q = quotes.get(option)
            if q is None or q.bid is None or q.ask is None:
                continue
            mid = (q.bid + q.ask) / 2
            if bid - option.strike - mid > p["min_value"]:
                return symbol, key, option, round(mid, 2)
        return None

    def _chain(self, stock):
        """One chain read per stock per day, not one per pass."""
        key = f"{stock.symbol}:{time.strftime('%Y-%m-%d')}"
        chain = self._chains.get(key)
        if not chain:
            chain = self.get_chains(stock)
            if chain:  # never keep an empty answer: read again next pass
                self._chains[key] = chain
        return chain

    # --------------------------------------------------------------- entries
    def _track_entries(self):
        now = time.time()
        for oid, rec in list(self.vars.entries.items()):
            order = self._orders.get(oid)
            if rec["done"] or order is None:
                continue
            if order.is_active():
                if not rec["cancel_sent"] and now - rec["sent_at"] >= self.parameters["cancel_seconds"]:
                    self.cancel_order(order)  # send it and move on; do not wait for the answer
                    rec["cancel_sent"] = True
                    self.vars.rest_until[rec["key"]] = now + 60 * self.parameters["cooldown_minutes"]
                continue
            self._entry_fill(order)  # final state: count any fill, including one during the cancel
            rec["done"] = True

    def _entry_fill(self, order):
        """Record the entry's cumulative fill and owe the new contracts a hedge."""
        rec = self.vars.entries.get(order.identifier)
        if rec is None:
            return
        filled = max(rec["filled"], self._filled(order))
        new = filled - rec["filled"]
        rec["filled"] = filled
        if new > 0:
            hedge = self._hedge_state(rec["symbol"])
            hedge["owed_contracts"] += new
            hedge.setdefault("calls", []).append([order.identifier, new])  # what a sell-back would close
            self._reconcile_hedge(rec["symbol"])

    # ---------------------------------------------------------------- hedges
    def _hedge_state(self, symbol):
        return self.vars.hedges.setdefault(symbol, {"owed_contracts": 0.0, "fills": {}, "open": None,
                                                    "open_qty": 0.0, "cancel_sent": False,
                                                    "refusals": 0, "blocked": False})

    def _owed(self, symbol):
        h = self.vars.hedges.get(symbol)
        if h is None:
            return 0.0
        return h["owed_contracts"] * self.parameters["hedge_shares"] - sum(h["fills"].values())

    def _reconcile_hedge(self, symbol):
        """The one place that sends or cancels a hedge for this stock."""
        h = self.vars.hedges[symbol]
        if h["open"] is not None:
            order = self._orders.get(h["open"])
            if order is not None and order.is_active():
                still_open = h["open_qty"] - h["fills"].get(h["open"], 0.0)
                if still_open > self._owed(symbol) + 1e-9 and not h["cancel_sent"]:
                    # A late fill on an older hedge: the open one now covers too much.
                    self.cancel_order(order)
                    h["cancel_sent"] = True
                return  # one hedge order at a time per stock
            if order is not None:
                self._hedge_fill(order)
            h["open"], h["open_qty"], h["cancel_sent"] = None, 0.0, False
        owed = self._owed(symbol)
        if owed <= 0 or h["blocked"]:
            return
        order = self.create_order(Asset(symbol), owed, "sell_short", order_type="market",
                                  time_in_force="day")  # day: brokers refuse GTC short sales on hard-to-borrow stocks
        self.submit_order(order)
        self._orders[order.identifier] = order
        h["open"], h["open_qty"] = order.identifier, owed

    def _hedge_fill(self, order):
        h = self.vars.hedges.get(order.asset.symbol)
        if h is not None:
            h["fills"][order.identifier] = max(h["fills"].get(order.identifier, 0.0), self._filled(order))

    @staticmethod
    def _filled(order):
        """Cumulative filled quantity reported for this order."""
        by_transactions = sum(float(getattr(t, "quantity", 0) or 0) for t in (getattr(order, "transactions", None) or []))
        reported = float(getattr(order, "filled_quantity", 0) or 0)
        filled = max(by_transactions, reported)
        if filled == 0 and order.is_filled():
            filled = float(order.quantity)
        return filled

    # ------------------------------------------------------------- callbacks
    def _on_fill(self, order):
        with self._lock:
            if order.identifier in self.vars.entries:
                self._orders.setdefault(order.identifier, order)
                self._entry_fill(order)  # hedge now, not on the next pass
            elif order.asset.asset_type == "stock" and order.asset.symbol in self.vars.hedges:
                self._hedge_fill(order)
                self._reconcile_hedge(order.asset.symbol)

    def on_partially_filled_order(self, position, order, price, quantity, multiplier):
        self._on_fill(order)

    def on_filled_order(self, position, order, price, quantity, multiplier):
        self._on_fill(order)

    def on_canceled_order(self, order):
        with self._lock:
            self._on_fill(order)  # a cancel can still carry a partial fill
            symbol = order.asset.symbol
            h = self.vars.hedges.get(symbol)
            if h is not None and h["open"] == order.identifier:
                self._reconcile_hedge(symbol)

    @staticmethod
    def _is_account_short_block(order, error):
        """True when the broker says the account itself is not approved for short selling."""
        raw = getattr(order, "raw_broker_payload", None)
        desc = raw.get("statusDescription") if isinstance(raw, dict) else ""
        reason = " ".join(str(x or "") for x in (
            error, getattr(order, "error", ""), getattr(order, "status_description", ""), desc,
        )).lower()
        if "hard to borrow" in reason or "htb" in reason:
            return False
        return any(phrase in reason for phrase in (
            "not approved", "not enabled", "not permitted", "not authorized",
            "not allowed to short", "cannot short", "short selling is not", "account type",
        ))

    def on_error_order(self, order, error=None):
        with self._lock:
            h = self.vars.hedges.get(order.asset.symbol)
            if h is None or h["open"] != order.identifier:
                return
            # Explicit broker refusal: permanent account blocks stop without retry; temporary refusals retry once.
            self._hedge_fill(order)
            h["open"], h["open_qty"], h["cancel_sent"] = None, 0.0, False
            h["refusals"] += 1
            if self._is_account_short_block(order, error):
                h["blocked"] = True
                self.vars.trading_halted = True
                closed = self._close_unhedged_calls(order.asset.symbol)
                self.log_message(
                    f"Account cannot short ({error}). Sold back {closed:g} unhedged call contract(s) "
                    "and halted new entries without retrying. Owner action needed.", color="red"
                )
            elif h["refusals"] > self.parameters["hedge_retries"]:
                h["blocked"] = True
                closed = self._close_unhedged_calls(order.asset.symbol)
                self.log_message(f"Hedge for {order.asset.symbol} refused {h['refusals']} times: {error}. "
                                 f"Sold back {closed:g} unhedged call contract(s); no new entries for that "
                                 "stock, other stocks keep trading. Owner action needed.", color="red")
            else:
                self.log_message(f"Hedge for {order.asset.symbol} refused ({error}); sending it once more.")
                self._reconcile_hedge(order.asset.symbol)

    def _close_unhedged_calls(self, symbol):
        """The hedge cannot be placed: sell back the call contracts it was meant to protect."""
        h = self.vars.hedges[symbol]
        unhedged = h["owed_contracts"] - sum(h["fills"].values()) / self.parameters["hedge_shares"]
        closed = 0.0
        for item in h.get("calls", []):
            entry = self._orders.get(item[0])
            qty = min(item[1], unhedged - closed)
            if entry is None or qty <= 0:
                continue
            self.submit_order(self.create_order(entry.asset, qty, "sell_to_close", order_type="market",
                                                time_in_force="day"))
            item[1] -= qty
            closed += qty
        h["owed_contracts"] -= closed
        return closed

    # --------------------------------------------------------------- restart
    def _rehydrate_once(self):
        """After a restart, read each recorded open order once by id; hedge only what was recorded."""
        if self._rehydrated:
            return
        self._rehydrated = True
        ids = [oid for oid, r in self.vars.entries.items() if not r["done"]]
        ids += [h["open"] for h in self.vars.hedges.values() if h["open"]]
        for oid in ids:
            if oid in self._orders:
                continue
            try:
                order = self.get_order(oid)
            except Exception as exc:  # unknown: keep the record and its stock blocked
                self.log_message(f"Could not read order {oid} after restart: {exc}", color="red")
                continue
            if order is not None:
                self._orders[oid] = order


if __name__ == "__main__":
    from lumibot.traders import Trader

    trader = Trader()
    trader.add_strategy(HedgedOptionScanner())
    trader.run_all()
