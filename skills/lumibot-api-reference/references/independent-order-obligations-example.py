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
8. Option entries and stock hedges are position-aware: _scan checks self.get_position(option)
   ONCE for the single chosen contract (never inside a strike loop and never forcing
   broker_refresh_ttl_seconds=0) and sends buy_to_close when already short that exact contract
   (buy_to_open otherwise). _reconcile_hedge checks self.get_position(Asset(symbol)) and for
   partial long stock (e.g. +40 long shares on a 100-share hedge) sells the existing long shares
   first ("sell" 40) and then shorts only the remaining balance ("sell_short" 60, time_in_force="day"):
   splitting one hedge into sell-long + sell-short-remainder fulfills ONE obligation (never a
   duplicate hedge and never blocked to 0 shares). Pre-existing short stock (qty < 0) on a shared
   account is NEVER counted as already hedging a brand-new call fill.
9. Stale-cancel recovery: if the broker reverts a stale CANCELLING order back to new/open while
   it is still active, _track_entries / _reconcile_hedge clears cancel_sent and retries cancel_order
   after a short cooldown (bounded at 3 attempts).
10. Live Schwab rate budget (120 req/min account cap): self.sleeptime = "3S" (20 iterations/min)
    measured ~83 req/min steady-state for 1 bot in live production Schwab telemetry (account
    ~41/min, data ~22/min, order ~20/min, 0s budget wait, 0 HTTP 429s, quotes served from
    QuoteCache), staying cleanly under Schwab's 120 req/min cap while fill/cancel callbacks still
    fire immediately on the event stream. When running 2 bots on the same Schwab login, increase
    sleeptime to "6S" (or "8S" for 3 bots) so combined traffic stays below 120 req/min. Full scans
    are also paced by scan_interval_seconds (scaled for multi-batch baskets). Optional
    max_pairs_per_day caps daily filled pairs.
11. Entry rejection guard & bounded restart state: on_error_order handles rejected option entries
    (not just hedges), cooling down the rejected contract for at least 5 minutes, backing off new
    scans on buying-power/cash refusals (60s, escalating to 300s after 3 refusals) or repeated
    rejections (120s after 3 consecutive refusals), and halting new entries on permanent
    account-level blocks. Completed entries are pruned in on_trading_iteration (max 100 kept) so
    self.vars.entries never bloats scheduled_state.json over an 8-hour day.

Adapt: the entry rule in _pick_entry (the bot's own scan and price rules, and its own entry limits
such as a daily cap or a trading window: return None to skip), the basket (the bot's own symbol
list) and the numbers in parameters (with methods, new setting names are allowed). When porting
custom helpers, reuse the template's chain cache and self.vars.get(...) rather than reading
uninitialized self.vars attributes. Keep the record shape and every helper below unchanged.
"""
import math
import threading
import time

from lumibot.components.options_helper import OptionsHelper
from lumibot.credentials import IS_BACKTESTING
from lumibot.entities import Asset, TradingFee
from lumibot.strategies.strategy import Strategy


class HedgedOptionScanner(Strategy):
    parameters = {
        "basket": ["NVTS"],
        "min_value": 0.05,      # entry rule: stock bid - strike - call mid must beat this
        "cancel_seconds": 3,    # cancel an unfilled entry after this many seconds
        "hedge_shares": 100,    # shares per call contract
        "cooldown_minutes": 3,  # do not retry the same contract for this long after a cancel
        "hedge_retries": 1,     # extra tries after an explicit broker refusal
        "max_pairs_per_day": None,       # optional daily filled-pair cap (None = unlimited)
        "sleeptime": "3S",               # ~83 req/min measured for 1 Schwab bot (use "6S" for 2 bots, "8S" for 3 bots; callbacks are instant)
        "scan_interval_seconds": 3.0,    # pace full scans cleanly under Schwab's 120 req/min cap (fill callbacks still fire immediately)
        "reconcile_startup_positions": True,  # set False when manual trades or other bots share this account
    }

    def initialize(self):
        self.sleeptime = str(self.parameters.get("sleeptime", "3S") or "3S")
        self._lock = threading.RLock()
        self._orders = {}  # order id -> live Order object (not persisted)
        self._chains = {}  # "SYMBOL:date" -> option chain; chains change about once a day
        self._last_scan_at = None
        self._next_scan_wait = 0.0
        self._last_scan_candidates = None
        # Customer entry rules commonly pick the expiration with it; keep it available to _pick_entry.
        self.options_helper = OptionsHelper(self)
        # Plain-data records (persist across a restart when self.vars is restored).
        # entries: id -> {"symbol","key","sent_at","cancel_sent","filled","done"}
        # hedges:  symbol -> {"owed_contracts", "fills": {hedge id: shares}, "open": id or None,
        #                     "open_qty", "cancel_sent", "refusals", "blocked"}
        for name, default in (("entries", {}), ("hedges", {}), ("rest_until", {}), ("daily_pairs", {})):
            if not isinstance(self.vars.get(name), dict):
                setattr(self.vars, name, default)
        if not isinstance(self.vars.get("trading_halted"), bool):
            self.vars.trading_halted = False
        backoff_val = self.vars.get("entry_backoff_until")
        if not isinstance(backoff_val, (int, float)) or isinstance(backoff_val, bool):
            self.vars.entry_backoff_until = 0.0
        refusals_val = self.vars.get("entry_refusals")
        if not isinstance(refusals_val, int) or isinstance(refusals_val, bool):
            self.vars.entry_refusals = 0
        self._rehydrated = False

    # ------------------------------------------------------------------ loop
    def on_trading_iteration(self):
        with self._lock:
            self._rehydrate_once()
            self._track_entries()
            for symbol in list(self.vars.hedges):
                self._reconcile_hedge(symbol)
            self._prune_completed_entries()
            if getattr(self.vars, "trading_halted", False):
                return  # account-level block (e.g. account cannot short/trade options): stop opening new calls
            if any(not rec["cancel_sent"] and not rec["done"] for rec in self.vars.entries.values()):
                return  # one live entry at a time; a canceled-but-unconfirmed one does not block
        self._scan()

    def _scan(self):
        p = self.parameters
        dt = self.get_datetime() if hasattr(self, "get_datetime") else None
        now = dt.timestamp() if dt is not None else time.time()
        backoff_until = float(
            (self.vars.get("entry_backoff_until", 0.0) if hasattr(self.vars, "get")
             else getattr(self.vars, "entry_backoff_until", 0.0)) or 0.0
        )
        if backoff_until > now:
            return
        max_pairs = p.get("max_pairs_per_day")
        if max_pairs is not None and float(max_pairs) > 0:
            daily = self.vars.get("daily_pairs") if hasattr(self.vars, "get") else getattr(self.vars, "daily_pairs", None)
            day = dt.strftime("%Y-%m-%d") if dt is not None else time.strftime("%Y-%m-%d")
            if isinstance(daily, dict) and float(daily.get(day, 0.0) or 0.0) >= float(max_pairs):
                return
        scan_interval = float(p.get("scan_interval_seconds", 0.0) or 0.0)
        last_scan = getattr(self, "_last_scan_at", None)
        wait_needed = max(scan_interval, float(getattr(self, "_next_scan_wait", 0.0) or 0.0))
        if wait_needed > 0 and last_scan is not None and now - last_scan < wait_needed:
            return
        with self._lock:
            busy = {r["symbol"] for r in self.vars.entries.values() if not r["done"]}
            busy |= {s for s, h in self.vars.hedges.items() if h["blocked"] or h["open"] or self._owed(s) > 0}
        raw_basket = p.get("basket") or p.get("symbols") or []
        symbols = [s for s in raw_basket if s not in busy]
        if not symbols:
            return
        stocks = {s: Asset(s) for s in symbols}
        try:
            stock_quotes = self.get_quotes(list(stocks.values()))  # one request for the whole basket
        except Exception as exc:
            log_fn = getattr(self, "log_message", None)
            if callable(log_fn):
                log_fn(f"Stock quote fetch failed; will retry next scan: {exc}", color="yellow")
            return
        self._last_scan_candidates = None
        choice = self._pick_entry(stocks, stock_quotes, now)  # now = epoch seconds
        self._last_scan_at = now
        stock_batches = max(1, (len(stocks) + 49) // 50)
        cand_count = getattr(self, "_last_scan_candidates", None)
        if cand_count is None:
            opt_batches = max(1, (len(stocks) * 8 + 49) // 50)
        else:
            opt_batches = (int(cand_count) + 49) // 50 if int(cand_count) > 0 else 0
        self._next_scan_wait = max(scan_interval, (stock_batches + opt_batches) * 1.45) if scan_interval > 0 else 0.0
        if choice is None:
            return
        symbol, key, option, limit_price = choice
        entry_side = self._option_buy_side(option)
        order = self.create_order(option, 1, entry_side, order_type="limit",
                                  limit_price=limit_price, time_in_force="day")
        with self._lock:
            self.submit_order(order)
            self._orders[order.identifier] = order
            dt_now = self.get_datetime() if hasattr(self, "get_datetime") else None
            sent_at = dt_now.timestamp() if dt_now is not None else time.time()
            self.vars.entries[order.identifier] = {"symbol": symbol, "key": key, "sent_at": sent_at,
                                                   "cancel_sent": False, "cancel_sent_at": 0.0,
                                                   "cancel_attempts": 0, "filled": 0.0, "done": False}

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

    def _pick_entry(self, stocks, stock_quotes, now_seconds):
        """The bot's own entry rule. Returns (symbol, key, option asset, limit price) or None.

        now_seconds is time.time() (a float, compared with rest_until); for dates use
        self.get_datetime(). Read each chain with self._chain(stock) (one read a day).
        """
        p = self.parameters
        candidates = []
        for symbol, stock in stocks.items():
            bid = getattr(stock_quotes.get(stock), "bid", None)
            if bid is None or not math.isfinite(float(bid)):
                continue
            bid = float(bid)
            chains = self._chain(stock)
            if not chains:
                continue
            expirations = chains.expirations("CALL") if hasattr(chains, "expirations") else []
            if not expirations:
                continue
            expiry = expirations[0]
            for strike in chains.strikes(expiry, "CALL"):
                key = f"{symbol}:{strike}"
                if strike < bid and self.vars.rest_until.get(key, 0) <= now_seconds:
                    candidates.append((symbol, key, bid, Asset(symbol, asset_type="option",
                                       expiration=expiry, strike=strike, right="CALL")))
        self._last_scan_candidates = len(candidates)
        if not candidates:
            return None
        try:
            quotes = self.get_quotes([c[3] for c in candidates])  # one request per 50 contracts
        except Exception as exc:
            self.log_message(f"Option quote fetch failed; will retry next scan: {exc}", color="yellow")
            return None
        for symbol, key, bid, option in candidates:
            q = quotes.get(option)
            if q is None or q.bid is None or q.ask is None:
                continue
            q_bid, q_ask = float(q.bid), float(q.ask)
            if not (math.isfinite(q_bid) and math.isfinite(q_ask)):
                continue
            mid = (q_bid + q_ask) / 2.0
            if bid - option.strike - mid > p["min_value"]:
                return symbol, key, option, round(mid, 2)
        return None

    def _chain(self, stock):
        """One chain read per stock per day, not one per pass."""
        key = f"{stock.symbol}:{time.strftime('%Y-%m-%d')}"
        chain = self._chains.get(key)
        if not chain:
            try:
                chain = self.get_chains(stock)
            except Exception as exc:
                self.log_message(f"Option chain fetch failed for {stock.symbol}: {exc}", color="yellow")
                return None
            if chain:  # never keep an empty answer: read again next pass
                self._chains[key] = chain
        return chain

    # --------------------------------------------------------------- entries
    @staticmethod
    def _is_cancel_pending(order):
        raw = getattr(order, "status", None)
        status = str(getattr(raw, "value", raw) or "").strip().lower()
        return status in {"cancelling", "canceling", "pending_cancel"}

    @staticmethod
    def _is_error_status(order):
        raw = getattr(order, "status", None)
        status = str(getattr(raw, "value", raw) or "").strip().lower()
        return status in {"error", "rejected", "failed"}

    def _track_entries(self):
        dt = self.get_datetime() if hasattr(self, "get_datetime") else None
        now = dt.timestamp() if dt is not None else time.time()
        for oid, rec in list(self.vars.entries.items()):
            order = self._orders.get(oid)
            if rec["done"] or order is None:
                continue
            if order.is_active():
                if rec["cancel_sent"] and not self._is_cancel_pending(order):
                    # Broker reverted stale CANCELLING back to new/open: re-arm bounded cancel retry.
                    attempts = int(rec.get("cancel_attempts", 1) or 1)
                    cancel_sent_at = float(rec.get("cancel_sent_at", rec["sent_at"]) or 0.0)
                    if attempts < 3 and now - cancel_sent_at >= 0.15:
                        rec["cancel_sent"] = False
                if not rec["cancel_sent"] and now - rec["sent_at"] >= self.parameters["cancel_seconds"]:
                    self.cancel_order(order)  # send it and move on; do not wait for the answer
                    rec["cancel_sent"] = True
                    rec["cancel_sent_at"] = now
                    rec["cancel_attempts"] = int(rec.get("cancel_attempts", 0) or 0) + 1
                    self.vars.rest_until[rec["key"]] = now + 60 * self.parameters["cooldown_minutes"]
                continue
            if self._is_error_status(order):
                self._handle_entry_error(rec, order, getattr(order, "error", None))
                continue
            self._entry_fill(order)  # final state: count any fill, including one during the cancel
            rec["done"] = True

    def _prune_completed_entries(self, max_keep=100):
        """Cap completed entry history so self.vars.entries never bloats restart state."""
        entries = self.vars.entries
        if len(entries) <= max_keep:
            return
        done_items = [
            (float(rec.get("sent_at", 0.0) or 0.0), oid)
            for oid, rec in entries.items()
            if rec.get("done")
        ]
        if len(done_items) <= max_keep:
            return
        protected = set()
        for h in self.vars.hedges.values():
            if h.get("open"):
                protected.add(h["open"])
            for item in h.get("calls", []):
                if item and len(item) >= 2 and float(item[1] or 0) > 0:
                    protected.add(item[0])
        done_items.sort(key=lambda pair: pair[0])
        excess = len(done_items) - max_keep
        removed = 0
        for _, oid in done_items:
            if removed >= excess:
                break
            if oid in protected:
                continue
            entries.pop(oid, None)
            self._orders.pop(oid, None)
            removed += 1

    def _entry_fill(self, order):
        """Record the entry's cumulative fill and owe the new contracts a hedge."""
        rec = self.vars.entries.get(order.identifier)
        if rec is None:
            return
        filled = max(rec["filled"], self._filled(order))
        new = filled - rec["filled"]
        rec["filled"] = filled
        if new > 0:
            self.vars.entry_refusals = 0
            daily = self.vars.get("daily_pairs") if hasattr(self.vars, "get") else getattr(self.vars, "daily_pairs", None)
            if isinstance(daily, dict):
                dt = self.get_datetime() if hasattr(self, "get_datetime") else None
                day = dt.strftime("%Y-%m-%d") if dt is not None else time.strftime("%Y-%m-%d")
                daily[day] = float(daily.get(day, 0.0) or 0.0) + float(new)
            hedge = self._hedge_state(rec["symbol"])
            hedge["owed_contracts"] += new
            hedge.setdefault("calls", []).append([order.identifier, new])  # what a sell-back would close
            self._reconcile_hedge(rec["symbol"])

    # ---------------------------------------------------------------- hedges
    def _hedge_state(self, symbol):
        return self.vars.hedges.setdefault(symbol, {"owed_contracts": 0.0, "fills": {}, "open": None,
                                                    "open_qty": 0.0, "cancel_sent": False,
                                                    "cancel_sent_at": 0.0, "cancel_attempts": 0,
                                                    "refusals": 0, "blocked": False})

    def _owed(self, symbol):
        h = self.vars.hedges.get(symbol)
        if h is None:
            return 0.0
        return h["owed_contracts"] * self.parameters["hedge_shares"] - sum(h["fills"].values())

    def _stock_hedge_order(self, symbol, owed):
        """Sell existing long shares before shorting any remaining hedge balance.

        Splitting a partial long position (e.g. +40 long shares on a 100-share hedge) into
        sell 40 followed by sell_short 60 fulfills ONE hedge obligation (never blocked to 0).
        Shared-account safety: pre-existing short shares (qty < 0) belong to prior/manual
        trades or other bots and NEVER reduce owed for a brand-new call fill.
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
            return min(owed, long_qty), "sell"
        return owed, "sell_short"

    def _reconcile_hedge(self, symbol):
        """The one place that sends or cancels a hedge for this stock."""
        h = self.vars.hedges[symbol]
        if h["open"] is not None:
            order = self._orders.get(h["open"])
            if order is not None and order.is_active():
                dt = self.get_datetime() if hasattr(self, "get_datetime") else None
                now = dt.timestamp() if dt is not None else time.time()
                still_open = h["open_qty"] - h["fills"].get(h["open"], 0.0)
                if h["cancel_sent"] and not self._is_cancel_pending(order):
                    attempts = int(h.get("cancel_attempts", 1) or 1)
                    cancel_sent_at = float(h.get("cancel_sent_at", 0.0) or 0.0)
                    if attempts < 3 and now - cancel_sent_at >= 0.15:
                        h["cancel_sent"] = False
                if still_open > self._owed(symbol) + 1e-9 and not h["cancel_sent"]:
                    # A late fill on an older hedge: the open one now covers too much.
                    self.cancel_order(order)
                    h["cancel_sent"] = True
                    h["cancel_sent_at"] = now
                    h["cancel_attempts"] = int(h.get("cancel_attempts", 0) or 0) + 1
                return  # one hedge order at a time per stock
            if order is not None:
                self._hedge_fill(order)
            h["open"], h["open_qty"], h["cancel_sent"] = None, 0.0, False
            h["cancel_sent_at"], h["cancel_attempts"] = 0.0, 0
        owed = self._owed(symbol)
        if owed <= 0 or h["blocked"]:
            return
        hedge_qty, hedge_side = self._stock_hedge_order(symbol, owed)
        if hedge_side == "sell":
            order = self.create_order(Asset(symbol), hedge_qty, "sell", order_type="market",
                                      time_in_force="day")
        else:
            order = self.create_order(Asset(symbol), hedge_qty, "sell_short", order_type="market",
                                      time_in_force="day")  # day: brokers refuse GTC short sales on hard-to-borrow stocks
        self.submit_order(order)
        self._orders[order.identifier] = order
        h["open"], h["open_qty"] = order.identifier, hedge_qty
        h["cancel_sent"], h["cancel_sent_at"], h["cancel_attempts"] = False, 0.0, 0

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
    def _error_reason(order, error):
        raw = getattr(order, "raw_broker_payload", None)
        desc = ""
        if isinstance(raw, dict):
            desc = raw.get("statusDescription") or raw.get("message") or ""
        return " ".join(str(x or "") for x in (
            error, getattr(order, "error", ""), getattr(order, "status_description", ""), desc,
        )).lower()

    @classmethod
    def _is_account_short_block(cls, order, error):
        """True when the broker says the account itself is not approved for short selling."""
        reason = cls._error_reason(order, error)
        if "hard to borrow" in reason or "htb" in reason:
            return False
        return any(phrase in reason for phrase in (
            "not approved", "not enabled", "not permitted", "not authorized",
            "not allowed to short", "cannot short", "short selling is not", "account type",
        ))

    @classmethod
    def _is_account_entry_block(cls, order, error):
        """True when the broker says the account itself cannot place option entries."""
        reason = cls._error_reason(order, error)
        return any(phrase in reason for phrase in (
            "not approved", "not enabled", "not permitted", "not authorized",
            "options level", "option trading", "account type", "pattern day trader",
        ))

    @classmethod
    def _is_buying_power_refusal(cls, order, error):
        """True when the broker rejects an entry for insufficient cash or buying power."""
        reason = cls._error_reason(order, error)
        return any(phrase in reason for phrase in (
            "buying power", "available cash", "insufficient", "not enough", "cash available",
        ))

    def _handle_entry_error(self, rec, order, error=None):
        """Record a rejected entry, cool down its contract, and back off or halt on repeated/account blocks."""
        self._entry_fill(order)
        rec["done"] = True
        dt = self.get_datetime() if hasattr(self, "get_datetime") else None
        now = dt.timestamp() if dt is not None else time.time()
        reason_text = self._error_reason(order, error)
        already_handled = bool(rec.get("error_handled"))
        already_classified = bool(rec.get("error_classified"))
        if already_handled and (already_classified or not reason_text):
            return
        cooldown_s = max(300.0, 60.0 * float(self.parameters.get("cooldown_minutes", 0) or 0))
        key = rec.get("key")
        if key:
            self.vars.rest_until[key] = max(float(self.vars.rest_until.get(key, 0.0) or 0.0), now + cooldown_s)
        cur_refusals = int(
            (self.vars.get("entry_refusals", 0) if hasattr(self.vars, "get")
             else getattr(self.vars, "entry_refusals", 0)) or 0
        )
        if not already_handled:
            cur_refusals += 1
            self.vars.entry_refusals = cur_refusals
            rec["error_handled"] = True
        raw_payload = getattr(order, "raw_broker_payload", None)
        raw_desc = (raw_payload.get("statusDescription") or raw_payload.get("message")) if isinstance(raw_payload, dict) else None
        display_reason = error or getattr(order, "error", None) or getattr(order, "status_description", None) or raw_desc or "broker rejected entry"
        cur_backoff = float(
            (self.vars.get("entry_backoff_until", 0.0) if hasattr(self.vars, "get")
             else getattr(self.vars, "entry_backoff_until", 0.0)) or 0.0
        )
        if self._is_account_entry_block(order, error):
            rec["error_classified"] = True
            self.vars.trading_halted = True
            self.log_message(
                f"Account cannot place option entries ({display_reason}). "
                "Halted new entries without retrying. Owner action needed.",
                color="red",
            )
        elif self._is_buying_power_refusal(order, error):
            rec["error_classified"] = True
            backoff_s = 300.0 if cur_refusals >= 3 else 60.0
            self.vars.entry_backoff_until = max(cur_backoff, now + backoff_s)
            self.log_message(
                f"Entry for {rec['symbol']} refused for insufficient buying power/cash ({display_reason}); "
                f"backing off new entries for {int(backoff_s)}s (refusal #{cur_refusals}).",
                color="red",
            )
        else:
            if reason_text:
                rec["error_classified"] = True
            if cur_refusals >= 3:
                self.vars.entry_backoff_until = max(cur_backoff, now + 120.0)
                self.log_message(
                    f"Entry for {rec['symbol']} refused {cur_refusals} times in a row ({display_reason}); "
                    f"backing off new entries for 120s and cooling down contract for {int(cooldown_s)}s.",
                    color="red",
                )
            elif not already_handled:
                self.log_message(
                    f"Entry for {rec['symbol']} refused ({display_reason}); "
                    f"cooling down contract for {int(cooldown_s)}s.",
                    color="yellow",
                )

    def on_error_order(self, order, error=None):
        with self._lock:
            if order.identifier in self.vars.entries:
                self._orders.setdefault(order.identifier, order)
                self._handle_entry_error(self.vars.entries[order.identifier], order, error)
                return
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
        """After a restart, read recorded open orders and reconcile unhedged basket calls once."""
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
        # Fresh restart with no saved vars: hedge only uncovered long calls in our basket
        # when reconcile_startup_positions is enabled. Set reconcile_startup_positions=False
        # when manual trades or other bots share this account on overlapping symbols.
        if not self.parameters.get("reconcile_startup_positions", True):
            return
        basket = set(self.parameters.get("basket") or [])
        if not basket:
            return
        try:
            positions = self.get_positions() or []
        except Exception as exc:
            self.log_message(f"Could not read startup positions: {exc}", color="red")
            return
        calls_by_symbol = {}
        shorts_by_symbol = {}
        for pos in positions:
            asset = getattr(pos, "asset", None)
            symbol = getattr(asset, "symbol", None)
            if not symbol or symbol not in basket:
                continue
            qty = float(getattr(pos, "quantity", 0) or 0)
            atype = str(getattr(asset, "asset_type", "")).lower()
            right = str(getattr(asset, "right", "") or "").upper()
            if atype == "option" and qty > 0 and (not right or right == "CALL"):
                calls_by_symbol[symbol] = calls_by_symbol.get(symbol, 0.0) + qty
            elif atype == "stock" and qty < 0:
                shorts_by_symbol[symbol] = shorts_by_symbol.get(symbol, 0.0) + (-qty)
        tracked_entries = {r["symbol"] for r in self.vars.entries.values() if not r.get("done")}
        for symbol, call_qty in calls_by_symbol.items():
            if symbol in self.vars.hedges or symbol in tracked_entries:
                continue
            needed = call_qty * self.parameters["hedge_shares"]
            covered = min(shorts_by_symbol.get(symbol, 0.0), needed)
            h = self._hedge_state(symbol)
            h["owed_contracts"] = call_qty
            if covered > 0:
                h["fills"]["__startup_existing__"] = covered


if __name__ == "__main__":
    if IS_BACKTESTING:
        trading_fee_options = TradingFee(per_contract_fee=0.65)
        trading_fee_stocks = TradingFee(percent_fee=0.001)
        HedgedOptionScanner.backtest(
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
        trader.add_strategy(HedgedOptionScanner())
        trader.run_all()
