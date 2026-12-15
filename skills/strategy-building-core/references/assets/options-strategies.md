---
name: options-strategies
description: Use for US options, spreads, single-leg options, wheel, covered-call, cash-secured-put, and options first-cycle rescue work.
---

--------------------------------------------------------------
OPTIONS STRATEGIES
--------------------------------------------------------------

Use this skill when generating, refining, or rescuing US-listed option strategies, including single-leg options, spreads, wheel strategies, covered calls, cash-secured puts, and volatility strategies.

Always also load `lumibot-options-helper` before changing options code.

First-cycle rules:
- Prefer SPY, QQQ, IWM, GLD, SLV, or the exact liquid optionable symbols the user named.
- Use `OptionsHelper` APIs and documented option entity patterns. Do not invent chain methods.
- Preserve the requested signals, thresholds, warmups, sizing, risk, and option structure. Repair technical defects in data availability, indicator computation, API usage, and state handling. If a trading-rule change is necessary, propose the exact change and obtain user approval before saving it; a smoke trade is not permission to weaken the strategy.
- For complex spreads, retain every requested leg and its liquidity/risk checks. Diagnose missing quotes and exact-contract selection before proposing any structure change.
- Never use `pd.np`; import numpy as `np`.

Common failure causes:
- Chains exist, but all spread legs fail strict price/spread checks.
- Expiration or strike helper names are invented or stale.
- Warmup/indicator gates run before a smoke option can be selected.
- The code assumes every option chain field is present.

Rescue guidance:
- Inspect logs for option-chain, expiration, strike, and quote messages.
- Query orders and trades. If orders are empty but chains/prices exist, trace each entry condition, its actual inputs, and contract availability. An unsatisfied requested condition is not itself a code defect.
- Make normal revisions only. Explain the technical defect repaired and verify that the requested trading rules and option structure remain intact.

Options Backtest Speed & Batching:
- Match `self.sleeptime` to the strategy's actual check cadence (such as `"1D"` for daily/weekly rules or `"1H"` for hourly checks) instead of polling `"1M"` and skipping most iterations.
- Cache `self.get_chains(underlying)` once per trading day in `self.vars` (keyed by date) rather than refetching the chain on every bar or entry check.
- Filter candidate expirations and strikes in pure Python first (narrowing by DTE range and distance from spot) before requesting any option prices, quotes, or Greeks.
- Batch multi-leg or narrowed candidate pricing with `self.get_last_prices(assets)` or `self.get_quotes(assets)` instead of serial `for` loops calling `get_last_price()` or `get_quote()` one contract at a time (never pass an unbounded full chain of 100+ strikes).
- Use `OptionsHelper` (`get_expiration_on_or_after_date(..., underlying_asset=...)`, `find_strike_for_delta(..., chains=chains)`, `get_option_chain_snapshot(...)`) instead of manual expiry-probing or strike-by-strike `get_greeks()` loops.
- Store selected option `Asset` objects in `self.vars` at entry and price only the held legs while a position is open; return early before any chain or strike lookup when already in a trade or outside the entry window.
- Guard daily/weekly entry attempts with a date latch in `self.vars` so a skipped or missing-quote check does not repeat all day.
- When speeding up an existing slow options strategy, optimize cadence, caching, and batching without altering entry rules, strike/DTE selection, sizing, profit targets, or stops.
