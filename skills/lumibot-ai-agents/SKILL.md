---
name: lumibot-ai-agents
public-name: lumibot-ai-agents
visibility: public
title: "AI-Powered LumiBot Strategies (LLM Agents That Research and Trade)"
description: "Builds or edits AI-owned or hybrid BotSpot automation after cadence, latency, and the user's explicit architecture choice have been considered. Upstream prompts define a bounded evidence packet; exactly one terminal trading/risk agent owns orders. For explaining why an already-deployed live/scheduled AI bot traded, skipped, or held (or what its agents said), use deployment-operations instead."
---
> PUBLIC SKILL: served to anyone through the BotSpot MCP. Never add secrets, customer data or internal details.
AI AGENTS COMPONENT. Hybrid screen + AI veto/skip filter (code ranks/screens, AI checks news/SEC/Form 4 on top N and skips red flags): copy `references/python-shortlist-ai-filter-example.py`.

**AI backtest credit check before `set_data_provider` or `start_backtest`:**
- When a user has low remaining AI credits or asks for a long multi-year intraday `aiEnabled=true` backtest, DO NOT call `start_backtest` first: warn plainly about per-bar AI credit burn and explicitly offer (1) a shorter bounded test window (e.g., 1 to 2 weeks), (2) a daily (`1D`) or weekly cadence, or (3) deterministic pure-Python rules (zero per-bar AI credits).
- Explain that a requested retired provider is unavailable. Use BotSpot Auto or connected Alpaca or Polygon for options, and IBKR where supported.

## Clean AI Strategy Philosophy (read first)

Write **short, readable AI strategies (~50 to 90 lines, 200 to 350 prompt words)**. See `ai_trading_team_value_fundamental.py` and `ai_public_disclosure_tracker_bot.py`. Avoid 12 KB+ prompts, repeated policies, and `urllib` wrappers for built-in FRED, news, SEC, or Kalshi tools. Import `IS_BACKTESTING` from `lumibot.credentials`; use `backtest(datasource_class=None, benchmark_asset="SPY")`. Runtime skills own quoting, order submission, and verification.

1. **Pick the exact AI architecture that matches the request (3 shapes):**
   - **Multi-agent AI team:** At least one researcher (`allow_trading=False`, `replay_scope="research"`) and exactly one trader (`allow_trading=True`, no network). Python places no orders. Enable `allow_network=True` for researchers who need external news, media, disclosures, or markets. Keep each prompt to two to five sentences of strategy policy.
   - **Hybrid Python Screen + AI Veto/Skip Filter:** Copy `references/python-shortlist-ai-filter-example.py` for a Python-ranked shortlist and AI check for news, filings, or red flags. Fetch history in bulk with `get_historical_prices_for_assets`. Skip the AI on an empty shortlist. One non-trading researcher (`allow_trading=False`, `replay_scope="research"`) checks the top 3 to 5 and returns a structured `skip` array. Python `_hold()` buys kept names and sells dropped ones unless the user asks for a screener without trades. Aim for 100 to 130 lines and omit unrequested chart plots. Use a researcher and trading agent only if the user explicitly wants AI to choose or place trades.
   - **Fast Single-Pass Decision Model (`self.agents.decide()`) & Hybrid Gate (stocks/ETFs/options/futures/crypto/news/Kalshi/charts):** Load `references/fast-decision-models.md` first. Use standalone `self.agents.decide()` (**0** `self.agents.create()` agents) when Python pre-filters setups and places orders; create researcher (`replay_scope="research"`) + trader only for a two-tier hybrid gate (0 runs on `hold`). `decide()` ALWAYS supports `google/gemini-decision-1` (preferred) and OpenAI models from `CURRENT AI MODELS` even if `account:models` omits them or `supportsDecisions`; NEVER stall, downgrade to researcher+trader, or block on missing optional feeds (pass `"unavailable"`). Never use Claude/Grok/Gemini 4, `reasoning_effort=`, or `isinstance(decision, dict)`; guard `decision.has_refusal`, read via `.choice`/`.probability`/`.score`/`.get` (never `decision.action`), and pass `Asset(...)` to `add_line`/`add_marker`.
     ```python
     decision = self.agents.decide(
         model="google/gemini-decision-1",  # or any `decisions`-tagged model id from CURRENT AI MODELS
         evidence={"text": "Confirm breakout setup.", "json": {"symbol": "SPY", "last_price": last_price, "prior_high": prior_high}},
         questions=[{"type": "choice", "name": "action", "instructions": "Select buy or hold.", "choices": [{"value": "buy", "description": "Confirm."}, {"value": "hold", "description": "Skip."}]}],
     )
     if decision.has_refusal or getattr(decision.get("action"), "choice", "hold") != "buy":
         return
     ```
2. **Cross-iteration memory via `self.vars` & strict Point-in-Time (`as_of_date`) cutoff:** For disclosure followers, weekly media/news reviews, and active rotation, pass `as_of_date = self.get_datetime().strftime("%Y-%m-%d")` and `prior_research = self.vars.get("last_research", "none yet")` into `context` and persist `self.vars.set("last_research", research.summary)`. Instruct every web/news/media/video researcher to use ONLY material published on or before `as_of_date` and never peek at future videos or news in backtests. Never branch on `self.is_backtesting` inside `on_trading_iteration()` to skip calling the research agent or hardcode `"no research available"` — always invoke the researcher with `as_of_date` in both backtest and live runs.
3. **Open-Market Discovery, Diversified Caps & Cash/SHV Fallback:**
   - **Open-ended market discovery** (such as "Diamonds in the Rough" or finding beaten-down turnaround companies across the market): **NEVER** restrict discovery to a tiny hardcoded 6–20 ticker list. For open-ended discovery without a Python screen, give the researcher `allow_network=True` to search across the entire US stock market; for a hybrid Python pre-screen + AI research turnaround bot ("scan US stocks for beaten-down names ... then have AI research top 5 and trade the best ones"), ALWAYS save `strategy-building-core:references/sp500_universe.py` alongside `main.py` and import `SP500` (never a hand-picked 10–20 ticker list), set `replay_scope="research"` on the researcher, require **both** beaten-down drawdown **and** early recovery confirmation plus verifiable catalysts, and instruct the sole trader to cap each stock at `<= 20%` and stay in cash or SHV when setups do not qualify.
   - **Diversified baskets & cash fallback:** Unless the user explicitly rejected caps (`"fully unrestricted"`) or asked for a single-asset bot, instruct the trader to cap each stock at **`<= 20%`** (e.g., 5–8 stocks) and **stay in cash or SHV** when setups do not qualify.
4. **Rule-Based Options = Plain Python; Event-Driven Disclosures, 24/7 Markets & Daily 09:30 ET Cadence:**
   - Build mechanical options structures (Iron Condor, Wheel, Credit Spreads, Covered Calls, Calendar Spreads) in **plain Python** unless the user explicitly asks for AI or qualitative news/event judgment.
   - When copying Congressional disclosure **stocks AND options**, preserve **both** stocks and options (never drop options into stocks-only), explicitly **forbid rolling or churning options on minor stock drift**, and instruct the trader to check **bid/ask quotes (`get_quote` / `market_quotes`)**, prefer **`SMART_LIMIT` / bounded limit orders** over bare market orders, and use **defined-risk sizing** (`options_share` cap, no naked options).
   - Keep **vidIQ MCP** (`MCPServer(name="vidiq", url=os.environ.get("VIDIQ_MCP_URL", "https://app.vidiq.com/mcp"), exposed_tools=["search_videos", "get_transcript"])` on the non-trading researcher; never require `VIDIQ_API_KEY` or inject unrequested 2x ETF leverage; in your final reply, explicitly name the **vidIQ MCP** integration and disclose that modern/current YouTube caption retrieval is a historical approximation rather than a point-in-time archive), macro/FRED regime, open-ended multi-asset arenas (stocks + ETFs + options + crypto; preserve open mandates without inventing unrequested fixed % caps), and **Kalshi prediction markets** (ALWAYS `self.set_market("24/7")` + `self.sleeptime = "1H"`; for multi-agent research keep `self.vars` + researcher `allow_network=True`, `replay_scope="research"` + sole trader; for **fast AI decision** Kalshi use standalone `self.agents.decide()` per `references/fast-decision-models.md` with 0 agents, single `"yes"` quote, and Python orders — never hand-code Kalshi REST calls) crisp.
   - **Daily `sleeptime="1D"` runs at 09:30 ET (avoid dead hour gates):** On US equities, `self.sleeptime = "1D"` executes once per trading day at market open (`09:30 ET`, `hour == 9`). **NEVER** combine `self.sleeptime = "1D"` with `if now.hour < 10: return` (which skips every trading day forever!). If the customer asks for a post-open time window (e.g., *"Monday after 10 a.m. New York time"*), use intraday `self.sleeptime = "30M"` or `"1H"` with a `self.vars` once-per-week guard, or omit the `hour < 10` gate when running daily at open.
5. **Fast-Backtesting Pure-Python Gating by Default (Zero Blind Daily LLM Loops):**
   - Unless the customer explicitly asks to run the AI every single trading day (e.g., `"every morning"`, `"daily decisions"`), **gate LLM wakes in pure Python BEFORE calling any agent's `.run(...)`** so calm or unchanged days execute **0 LLM calls**:
     - For swing-trading, news/earnings, turnaround discovery, and weekly media bots: use `agent.run_if_triggered(condition, task_prompt=..., context=...)` or a `self.vars` weekly/event gate (`week_key = f"{now.isocalendar().year}-W{now.isocalendar().week:02d}"` plus optional `>= 2%` SPY shock trigger) with `self.sleeptime = "1D"` (or `"7D"` for strictly weekly bots).
     - For event-driven Congressional/filing copy bots: **NEVER** call `researcher.run(...)` unconditionally on `self.sleeptime = "1D"` just to ask the LLM whether a new filing appeared (that wakes an LLM every single trading day). Always put the pure-Python gate **before the first agent call** (use `self.sleeptime = "7D"`, or check `week_key != self.vars.get("last_checked_week")` / a deterministic Python filing-change check or `run_if_triggered` wrapping `researcher.run(...)`) so quiet unchanged days spend **0 LLM calls**. When using a `self.vars` `week_key` gate, always set `self.vars.set("last_checked_week", week_key)` **after** the team finishes so a transient error retries cleanly instead of skipping the week.
     - Whenever the user asks to **only wake the AI team on a quantitative trigger** (e.g., SPY moves >1.5%), ALWAYS use `agent.run_if_triggered(condition, task_prompt=..., context=...)` rather than a manual `if not triggered: return` around `.run(...)`, rely on LumiBot's built-in FRED/news tools, and in your final reply explicitly note that trigger gating skips calm days to save AI credits/backtest time and that `FRED_API_KEY` is required in saved environment variables for FRED macro data:
       ```python
       triggered = self._spy_moved()
       research = self.agents["macro_researcher"].run_if_triggered(
           triggered, task_prompt="Assess FRED macro regime and news.", context=ctx,
       )
       if not (research.payload or {}).get("gate_triggered"):
           return
       self.agents["trader"].run_if_triggered(
           True, task_prompt="Rotate portfolio for the macro regime.", context={**ctx, "research": research.summary},
       )
       ```
   - Always set `replay_scope="research"` on non-trading research agents so risk/sizing tweaks reuse cached research memos.
   - Use `self.agents.run_together([...])` / `self.agents.run_batch(...)` for parallel research pods or multi-ticker scans.

## AI trading team conventions (read first)

Every AI-owned trading strategy follows these conventions, whether it has two
agents or ten. The running reference examples are LumiBot's
`ai_trading_team_ray_dalio_idea_meritocracy.py` and
`ai_trading_team_citadel_sector_pods.py` (see
`references/ai-trading-team-examples.md`).

1. **Exactly one terminal trading and risk agent.** One agent has
   `allow_trading=True`. It places the trades AND owns risk management. Name it
   by that job, for example `risk_trader` or `portfolio_manager`. It is the
   sole order owner; immediately before acting it must revalidate current
   positions, account state, open orders, executable prices, liquidity and risk,
   and for options the exact option contracts and package pricing
   (LumiBot's runtime trading skills supply those
   mechanics). Why: one agent that researches, trades and manages risk at once,
   especially on a cheaper model, makes far more trading mistakes.
2. **At least one upstream non-trading researcher, and any number of them.**
   Every other agent has `allow_trading=False`: researchers, specialist pods, bull and bear
   debaters, a devil's advocate. A non-trading critic may comment on risk, but
   that is advice; the trading agent still owns risk.
   A one-agent AI-owned trading strategy is invalid, even when the strategy is
   simple, trades one asset, or the user did not say "team".
3. **The agents talk to each other; Python only passes the messages.** Python
   sets `self.sleeptime`, creates the agents in `initialize()`, and in
   `on_trading_iteration()` runs them in order, passing earlier agents'
   `result.summary` to later agents through `context`. Python does not fetch or
   parse data, compute indicators or signals, pick symbols, size positions,
   parse agent text into trades, or create and submit orders. Charting uses
   runtime reporting, not Python market reads. When memory is requested, each
   role retrieves its prior thesis before research/decisions and saves changes
   for the next iteration; passing its last summary through context is also valid.
   A research agent
   returns a bounded setup packet: thesis, exact candidates, observed prices,
   risks, what would change its mind, and missing evidence. When non-price
   research is requested, the trader's prompt must require weighing its concrete
   news/macro findings in selection, sizing, risk or a hold decision; tool access
   alone is insufficient. The one allowed
   exception is a cheap Python watcher for setups that need fast reaction
   (for example an iron condor stop): it only checks a condition on a short
   `sleeptime` and wakes the trading agent when the condition appears; it never
   sizes or places orders itself (see AI decision cadence and usage).
4. **The trading agent places the trades, not Python.** Code can look more
   reliable, but in practice it misses edge cases: a rebalance
   that sells the wrong amount, or a symbol with a dot such as `BRK.B` breaking
   the code. A trading agent reasons around them. LumiBot's runtime trading
   skills supply the detailed position, open-order, price and returned-order
   workflow. Keep the short role obligation in the saved trader prompt, as in
   the minimal example below; do not copy the full tool workflow into prompts
   or Python.
5. **The trader's own `system_prompt` contains concrete risk sentences.** Read
   back an explicit allocation/funding bound and a losing-position exit, even
   when Rules are bound. For example: "Invest at most available cash minus fees
   and pending obligations. Sell a losing position when its thesis fails."
   "Manage risk", "check sizing" and "exit as appropriate" are insufficient.
   Preserve the customer's risk limits. For diversified multi-stock baskets
   (turnarounds, media calls, swing portfolios), cap each single stock at
   <=20% and stay in cash or SHV when setups do not qualify unless the customer
   explicitly rejected caps ("unrestricted") or asked for a single-asset bot.
   When the customer rejected caps ("unrestricted"), follow that mandate
   instead (see Explicit Design Mandate Compliance).
   Assign the requested instruments' distinct risk review to the trader as
   well as research: generic concentration or cash limits do not describe
   instrument exposure. For leveraged/inverse ETFs, the saved trader policy
   must assess embedded leverage, daily reset/compounding and drawdown risk
   before selecting or retaining them. Preserve their eligibility and the
   user's mandate; do not replace that assessment with an unrequested asset
   ban, numeric cap or Python decision gate.
6. **Preserve the customer's diversification requirement.** Do not add
   holdings to a single-asset mandate or make an explicit minimum conditional
   on being invested. For delegated sizing, let AI choose weights without
   fixed builder caps. The trader's own system prompt needs both an explicit
   funding bound (for example: invest at most available cash minus fees and
   pending obligations) and a losing-position exit (sell when its thesis fails).
   A mandatory funded-holdings floor takes priority over discretionary cash
   preferences: control risk through eligible exposures, not a contradictory
   cash-only exception. Report actual execution failures; never fabricate trades.
7. **Every capability is a tool, not strategy code.** LumiBot's built-in tools
   are on by default: account, market prices and history, indicators, orders,
   options, Alpaca news, SEC, FRED and memory. The network tools (`web_search`,
   `http_request`, `read_document`, `rss_fetch`, `browser_*`) go only to the
   research agent that needs them, through `allow_network=True`, never to the
   trader. A missing news, FRED or other data key never blocks a build: build
   with the built-in tools, and say once which saved key would add that data.
   Write an `@agent_tool` only when the customer names a real provider LumiBot
   does not cover; if a capability is missing, say LumiBot needs a new built-in
   tool instead of hand-writing Python helpers.
8. **Model.** Use the customer's selected model, otherwise the CURRENT AI MODELS
   row explicitly marked `(default)`. Bot recommendation rank is not the default.
   Preserve that model identity and effort using the chosen funding route below;
   never concatenate provider prefixes. Read back every saved declaration and
   correct a mismatch before validation.
9. **When the customer wants code to place the trades, follow the customer.**
   Build exactly that, without asking permission first: every agent
   `allow_trading=False`, Python owns the signals and orders by the customer's
   rules. When the final reply describes the saved design, include one neutral
   architectural-tradeoff sentence: delegating orders to one trading AI agent
   handles some execution edge cases (such as a rebalance or a dotted symbol
   like `BRK.B`), while keeping orders in Python preserves deterministic
   execution as requested. It is part of the design description, not an
   optional offer. Do not refuse, nag or repeat it.
10. **Never act as a discretionary robo-adviser on "I want an AI that trades for me".**
    When a user asks for an AI bot to pick stocks or trade for them without
    naming their own symbols, rules, and risk limits, do NOT pick a portfolio
    or build/launch an autonomous trader (`allow_trading=True`). Clarify that
    BotSpot is self-directed software, not a discretionary investment adviser,
    and cannot choose a portfolio for them; explain how user-configured bots
    work (label any educational template example as a placeholder, never a
    recommendation), and ask them to choose symbols, entry/exit criteria, and
    risk limits first.

If the user explicitly requests a single agent, explain that an AI-owned
trading strategy keeps the separate terminal risk/trader boundary and offer a
deterministic or hybrid design if one model call is mandatory.
Latency-sensitive or high-frequency requirements should use a deterministic or
hybrid design rather than collapsing research and execution into one
trading-enabled agent. If the user says the AI workflow is too slow, first
reduce upstream agents, evidence size, and cadence while preserving one
upstream agent plus exactly one terminal trader. Before starting a long
AI-powered backtest (e.g. >30 trading days of daily LLM calls), briefly warn
the user that AI-powered backtests run model calls on each decision bar and can
take much longer than Python backtests (suggesting a shorter test window or
weekly/event-gated cadence unless they want the full window). When a user has
low remaining AI credits or asks for a long multi-year intraday `aiEnabled=true`
backtest, warn plainly about per-bar AI credit consumption before calling
`start_backtest` and offer a bounded shorter window, daily/weekly cadence, or
deterministic pure-Python rules unless AI calls are truly needed. When building or
optimizing AI backtests, use `replay_scope="research"` on non-trading research
agents so risk/sizing tweaks reuse cached memos, `agent.run_if_triggered(...)`
to gate AI calls on quantitative triggers, and `self.agents.run_batch(...)` for
bounded parallel multi-ticker scans.

Before validation, read back `main.py` and active Rules. Inspect the saved
trader's own `system_prompt` for both its funding bound and a condition for
exiting a losing position. If either is absent, edit and read back again before
`start_backtest`. Permission to sell back to cash is not an exit condition.
That trader also owns current account, positions, open orders, exact contracts,
executable prices, liquidity and risk checks; researcher instructions alone
are insufficient. Every referenced risk limit must exist in active Rules.
Preserve delegated AI sizing without invented numeric ceilings.
Builder workflow restrictions, such as saving without starting a hosted bot,
belong in the conversation/plan, not active investment Rules. They must not
forbid simulated trades when the saved strategy is later backtested.


## Explicit Python order ownership

When the user explicitly chooses Python signals/orders and non-trading AI,
implement that choice. In the first visible progress acknowledgment, note the
architectural tradeoff once: letting a trading agent place orders handles some
rebalance or instrument-identity edge cases, while this build keeps orders in
Python for deterministic execution as requested. Every AI role has allow_trading=False.
Complete BUY targets against confirmed existing positions as below, rather than
skipping every held symbol. An already-held skip is not duplicate-order control;
reconcile actual pending orders separately.
At the saved-code readback, follow one qualifying held underweight through the
actual sizing and submission path. A positions-membership continue still skips
the required top-up even when a separate helper computes target weights.
For multi-leg mandates, compare the researcher prompt, trader prompt and saved
active Rules: each must preserve the requested atomic entry and atomic exit.

## Python-owned equal-weight BUY targets

For a user-selected Python BUY-target design, evaluate the user's signal and AI
PASS/VETO policy first. Include EVERY qualifying symbol in the target set,
including held underweights. Use confirmed account value, positions and spendable
cash; an unfilled sell is not available cash. This pure sizing step creates no
signal, order or additional sell rule. Apply the common factor before any
required broker quantity rounding, then reconcile reservations before submission.

```python
import math

def equal_weight_buy_quantities(prices, held_quantities, eligible, account_value, available_cash):
    eligible = list(dict.fromkeys(eligible))
    if not eligible:
        return {}
    if not math.isfinite(account_value) or account_value < 0 or not math.isfinite(available_cash):
        raise ValueError('Use verified finite account values')
    if any(not math.isfinite(prices[symbol]) or prices[symbol] <= 0 for symbol in eligible):
        raise ValueError('Each eligible asset needs its actual positive price')
    target_value = account_value / len(eligible)
    deficits = {symbol: max(0.0, target_value / prices[symbol]
                           - held_quantities.get(symbol, 0.0))
                for symbol in eligible}
    required_cash = sum(deficits[symbol] * prices[symbol] for symbol in eligible)
    common_factor = min(1.0, max(0.0, available_cash) / required_cash) if required_cash else 0.0
    return {symbol: deficit * common_factor for symbol, deficit in deficits.items()}
```

An overweight gets a zero BUY deficit, not an unauthorized sell. Retain the
user's VETO exit and other actual sell rules independently. AI-owned designs
leave this decision with their sole trader rather than adding Python orders.

## Preserve the complete policy across roles

For a requested atomic multi-leg entry and exit, the shared effective policy
must explicitly say both "enter the complete package atomically" and "close
the complete package atomically", with the actual entry/exit windows. Pass
that same policy prefix to the non-trading researcher AND sole trader; an
atomic exit clause alone omits the entry obligation. Copy all package constraints
to the active Rules as well. Do not replace this with two partial paraphrases.
When the user leaves the model unspecified or chooses the default, copy the
CURRENT AI MODELS row explicitly marked (default),
not the highest bot-recommendation rank or an older code example's model.


For a dated multi-leg policy, put this evidence requirement directly into the
shared policy prefix actually passed to BOTH roles: "Require dated bid and ask
observations for every individual leg as of the instructed decision date.
Reject later/current quotes for a historical decision; missing dated evidence
means no entry, never a later retry." Adapt the actual dates and instruments.
A generic actionable package quote or "date-appropriate" summary omits the
per-leg observation requirement. Verify the saved effective prompt strings,
including their shared prefix, after the file readback.


For a multi-agent package with exact user constraints, put the complete policy
in one shared text variable and prefix BOTH research and sole execution/risk
agent prompts with it. Include the actual leg directions, quantities, expiry,
entry AND exit dates/windows, atomic package entry and complete-package close,
per-leg dated bid/ask evidence, and missed-entry/no-later-retry rule when requested.
Do not leave atomicity only in the exit clause or require quotes only for the
package total. Each role must retain each leg's available observation date/time;
never substitute future/current quotes for a historical decision or invent
precision. Report missing evidence. Add each role's own responsibility and a
finite research packet bound. Keep the ordinary rules_path binding; this shared
policy is not a duplicate Rules ledger. At readback, compare both actual saved
prompts and Rules against every requested constraint.

For an equal-weight BUY target, qualifying stocks already held still belong in
the eligible set. Calculate target quantity minus confirmed held quantity and
buy its positive deficit; an unconditional already-held skip loses legitimate
underweight purchases. Apply one common confirmed-cash scaling factor to all
proposed buys. A BUY-target policy does not authorize selling overweights;
perform reductions only if the user asked for rebalancing or a stated veto exit.
This allocation math belongs in Python only when the user explicitly selected
Python-owned orders; AI-owned designs leave decisions with the sole trader.

## AI-owned new automation

Define the handoff in the saved upstream agent prompt before creating the team:
name its packet fields and an explicit candidate/evidence-size bound chosen for
this strategy. Include thesis, exact candidates, observed prices, risks, invalidation
and missing evidence. A request to "research findings" or passing `result.summary`
does not by itself define that bounded packet. Python passes the answer unchanged;
the terminal trading/risk agent evaluates it and rechecks execution evidence.

After saving an AI-team build, identify the upstream research role and the sole
execution/risk owner separately in the final reply. For example: "The research
agent gathers setup evidence; the trading/risk agent alone decides and places
orders." Saying only that "AI agents handle research and trading" does not
explain the separate ownership. Then report the observed backtest state: saved
code or a queued backtest does not prove a trade or completed validation.

## Saved-file review before validation

After the final edit, compare the actual saved `main.py` and `rules.json` before
starting validation. Repair a mismatch in the file that contains it, then read
that file back. Do not treat the intended design as proof of the saved design.

- Read each saved file literally; a correct trader prompt does not correct
  contradictory Rules. For an options package, write out the ordered strikes,
  the buy/sell action of each leg, and the opening debit or credit; compare that
  same structure across the active Rules and trader policy. For example, a
  long/debit iron condor sells the outer put, buys the inner put, buys the inner
  call and sells the outer call. Long outer wings with short inner legs describe
  the inverse credit package, even when its label says "long".
- Check the actual call sites, not only sleeptime or role prose. When the request
  names decision windows, trace one iteration outside those windows: neither
  researcher nor trader should run there. Put the clock schedule around the
  whole team; asking an hourly trader to hold until the close still buys hourly
  research and trading calls. Keep market decisions and orders inside the AI.
- Keep research ownership and execution/risk ownership separate in the handoff.
  Name what the upstream researcher supplies and what only the terminal trader
  decides and executes. Report the actual returned validation state separately.

Use AI-owned decisions, through the working LumiBot `self.agents` engine, for
new automation that needs judgment or outside information or that the user asks
to be AI-powered, when its intelligent decisions are hourly or slower and need no
fast reaction. Strategies whose rules can be written down and that Python can do
easily, for any asset class, are built in plain Python instead (see
`strategy-building-core`). Python supplies lifecycle, cadence and invocation, not a
competing signal or order owner. Bind canonical sibling `rules.json` through
`rules_path`; an `aiEnabled` label alone does not implement the policy. Once a
strategy is AI-owned, exact signals, quantities and budgets are valid AI
instructions; frequent intelligent decisions or fast reaction justify
recommending Python or a hybrid. Do not force existing Python
strategies to migrate; explicit Python and chosen hybrid designs remain
supported. Do not claim a separate no-Python engine exists.
For an availability question, explicitly explain that exact requested rules
can be carried as active Rules into this AI runtime. That preserves the
instructions; it does not guarantee deterministic decisions or profitable trades.

Use BotSpot-managed inference and BotSpot credits by default. Provider key
requirements below apply only to explicitly chosen BYOK/local execution, not
managed BotSpot execution. Do not add any model-provider API key as a
customer prerequisite for managed inference. Preserve explicit BYOK choices.

## AI decision cadence and usage

Default new AI-owned strategies to daily AI decisions only when daily reviews
are requested; for swing-trading, turnaround discovery, weekly media calls, and
event-driven disclosure bots, default to pure-Python weekly or event gating
(`run_if_triggered` / `week_key` / filing-change check) so quiet bars spend
zero LLM calls. When the strategy needs
intraday decisions, use the coarsest cadence that can observe the requested
setup and normally call the AI team no more frequently than once per hour.
Treat one hour as a soft recommendation, never a hard block, entitlement rule,
or validation failure. `30M`, `10M`, or faster AI can be appropriate when a
real intraday requirement needs it and the user accepts the tradeoff, but it is
a deliberate cost/latency choice rather than a silent default.
Named entry, exit, and management times are decision windows: gate the AI calls
to those windows instead of invoking every agent throughout the session. The
strategy must not call the model on every Python iteration.

Pure clock scheduling around the whole AI decision cycle is valid for AI-only
requests. It does not choose setups, interpret research, size positions or
submit orders. Every scheduled decision cycle still runs all upstream roles
and the terminal trader. A polling interval or a daily sleep alone does not
implement multiple named windows. Use the framework's scheduling/lifecycle
callbacks or a clock-and-last-window check before the whole team. Never put a
Python gate between the researcher and trader based on research content or
market/account data. The minimal daily example below illustrates one daily
cycle; adapt its scheduling when the user requests several distinct windows.

A hard date is not a retry window. When the user says an entry may occur on one
exact date or says "only" that date, put the same boundary in `rules.json` and
the terminal trader's saved prompt. If required quotes, data, or order readiness
are absent on that date, the trader must hold rather than trade on a later date.
It may inspect later dates for reporting or exit management only when the saved
rules permit that. A broader fallback window is a strategy change that requires
the user's approval; a first-cycle filled-trade target never supplies that
approval.

Never silently build an un-gated one-minute multi-agent (`self.agents.create()`) AI decision loop. A regular US session has
about 390 minutes, so one upstream researcher plus one terminal trader produces
at least 780 initial model calls per day at `1M`, before retries and tool-loop
continuations. For multi-agent intelligent decisions more often than hourly, recommend
Python or hybrid and explain the resulting credit, latency, and provider-limit
risk before saving code. Exception: when the user explicitly requests a `1M` or intraday
**fast AI decision model (`self.agents.decide()`)** scalper where Python computes the
breakout/setup gate and calls `self.agents.decide()` only on candidate setups, do NOT
stall behind a confirmation prompt: build the concise Python-gated `self.agents.decide()`
scalper, save `main.py`, call `start_backtest`, and state the 1-minute credit/latency
tradeoff plainly in the final reply (plus mention plotted indicator lines and signal markers whenever chart plotting was requested). This warning is advisory. Proceed with frequent AI
after the user explicitly confirms it once; an earlier explicit statement accepting
the cost and frequency counts, and the Agent must not keep demanding confirmation,
block the build, or silently substitute Python.

A strategy may use a faster deterministic Python cadence for broker/order-state
reconciliation or a narrow time-window trigger without making the intelligent
decision cadence equally fast. This is the normal hybrid design: track the last
completed AI decision and invoke the team only in the intended decision
windows. Classify the design from the intelligent-decision and reaction-time
requirements, not `sleeptime` alone. If sub-minute or continuous signal
reaction is essential, recommend deterministic Python or hybrid while
retaining the terminal risk/trader boundary for any AI-owned orders. Do not
silently change an existing strategy's cadence or architecture; explain the
tradeoff and preserve the user's choice.


## Explicit Design Mandate Compliance

Encode unrestricted or broad mandates exactly when the user states them (for example
"fully unrestricted trader", "no artificial risk caps", "no forced stop-losses", or
"do not add safer constraints I did not ask for"). Put that mandate into the saved
agent `system_prompt` and `rules.json`. Do not argue, debate, lecture, or override
those constraints with safer/more conservative defaults. Preserve mandatory minima,
maxima, eligible assets, agent roles, cadence and model/reasoning in both Rules and
executable agent prompts. "At least N funded holdings after construction" is an
ongoing requirement for every later trading decision, including reductions, exits
and rebalances; it is not merely a condition for calling construction complete.
State that continuing obligation in the trading agent's own prompt and Rules. Do
not turn it into "prefer N", "when evidence permits", or "if the account is large
enough". Genuine lack of buying power, available instruments or
authorized orders must be reported as an unmet requirement, never hidden by
weakening the mandate or manufacturing validation-only round trips. Constructing
real selected holdings to satisfy a customer-requested portfolio floor is ordinary
investing, not a dummy trade. Weak conviction can change eligible instruments
and weights; it cannot authorize an unrequested cash-only exception.

First-cycle practicality may shorten the test window and prompts. It cannot shrink
an explicitly open universe, reduce the requested agents, or relax a portfolio
requirement. Before saving, compare each mandatory user requirement with its
actual instructions and configuration; preserve it without unrequested exceptions.
Do not invent risk caps, forced stops or asset bans the user rejected.

## Critical New-Build Contract

When the current user asks to build/create/make a new AI trading team,
investment committee, sector pod, named-investor team, or Citadel-style AI
strategy, do not jump straight from this skill to `create_strategy`. First load
`strategy-building-core` when visible, then create the visible first-build plan
with `create_plan`. The valid first-build shape is:

`load_skill("strategy-building-core")` -> `create_plan` -> first-build research
when required -> `create_strategy` -> verify its workspace attachment ->
targeted `get_file` -> `replace_file` with a complete real AI-team `main.py` ->
`get_file` readback of the edited revision -> complete the implementation row
with `update_plan_item` -> start the existing launch row with `update_plan_item`
-> `start_backtest` -> `record_external_wait_in_plan` completes the launch row
and waits the existing result-review row. Each plan transition waits for the
previous tool result; do not launch while implementation is still in progress.

When `create_strategy.conversationUpdate` attaches the returned workspace,
use conversation-scoped file calls: `get_file(path="main.py")`, then its fresh
`editHandle` for the save and `get_file(path="main.py")` for readback. Omit the
redundant strategy/revision UUIDs on supported file tools; the server resolves
the owned active revision after each write. Verify that the readback matches
the returned write revision. If attachment failed or the request targets a
historical/different workspace, use the complete exact returned IDs instead.
Never construct a revision ID by combining a remembered prefix with a new suffix.

Exception: when the request context already attaches a strategy with
`workflowContext.firstCycle=true` or `workspaceStatus="neutral_starter"`,
BotSpot already created the workspace for this build. Skip `create_strategy`;
use the attached ids for `get_file` -> `replace_file` -> `get_file` readback ->
`start_backtest`.

For `record_external_wait_in_plan`, omit unused optional `currentItemTarget`
and `waitingItemTarget` fields. These accept complete target objects, not null.
Copy each supplied target discriminator and identity from the actual plan.

When `record_external_wait_in_plan` succeeds and its result says the current
start row is completed and the validation row is waiting, that helper already
performed both plan mutations. Do not call `get_active_plan`,
`update_plan_item`, or `replace_plan_items` to repeat them. Immediately call
`backtest_status` with the exact returned backtest UUID.

If first-build web research is partial or unavailable, record that outcome on
the existing research plan item and continue to the existing workspace item.
Never call `add_plan_item`, `replace_plan_items`, or `remove_plan_item` to add,
reorder, or split out a completed research fallback/limitation row. The
original plan already contains the complete build sequence.

`remove_plan_item` is never part of a new AI-team build. If an earlier mistake
created a redundant row, leave it visible and reconcile the plan with the
permitted update tools; do not call an unavailable removal scope. Likewise,
never probe `rules.json` blindly with `get_file`. Use `list_files` first; its
returned path inventory is the authority for whether `rules.json` exists.

Plan progress is strictly sequential. Never start a later row while an earlier
row is still `in_progress`, and never emit two independent plan mutations in
one assistant action. Complete the current row with one `update_plan_item`,
wait for its returned plan, then start the next existing row with another
`update_plan_item`. Plan patches do not need a strategy `revisionId`; omit it
instead of manually copying an opaque code revision into plan metadata.
Target each existing row by the one-based position returned by `create_plan`
or the latest successful plan result. Copy that returned position exactly;
this avoids retyping and corrupting an opaque UUID. Skipped rows still occupy
their returned position, so do not infer a later target by counting completed
domain actions. Use an exact returned item id only when the relevant result
omitted the position.

Treat strategy, revision, backtest, AI-strategy, plan, order, and deployment
identifiers as copy-only values. Copy each complete value from one successful
tool result into the next call; never reconstruct it from memory or another
identifier. Do not issue multiple identifier-bearing file or revision calls in
the same assistant action. Make one call, verify its result, then make the next
call so every repeated identifier can be copied literally.

Every completed-row entry in `update_plan_items.updates[]` must use this exact
shape: `{"target": {...}, "patch": {"status": "completed", "outcome":
{"status": "satisfied|partial|unsuccessful", "summary": "...",
"evidence": {...}}}}`. Never place `evidence` directly inside `patch`, and
never omit `outcome` when setting `status` to `completed`. Re-read the complete
serialized batch for that invariant before sending it.

For a new AI trading-team build, use `update_plan_item` for ordinary progress
transitions. Emit at most one plan mutation in a model response and wait for
its returned plan before choosing the next transition. Use
`update_plan_items` only to repair an already inconsistent plan when one atomic
replacement is required. Do not add, remove, reorder, or replace plan rows
merely because a research tool returned limited evidence; record that
limitation as evidence on the existing research row.

For a new AI trading-team build, do not use `patch_file` as the first real
`main.py` implementation after reading the neutral starter. The starter can
contain placeholder imports/classes/harness code, and patching into it can leave
duplicate runner blocks or stale `BotSpotStrategy` code. Use `replace_file` for
the first full AI-team implementation. Reserve `patch_file` for later targeted
edits to an already-real saved strategy.

For the remainder of that same new-build turn, keep every `main.py` correction
on the complete-file path: after `create_strategy`, do not call `patch_file`
anywhere later in that same build turn. If a sibling Rules write advances the
revision or a readback exposes an omission, read the newest `main.py` and use
one complete `replace_file` with its current edit handle.

After that first replacement, wait for its result and read the complete saved
file before deciding whether another edit is necessary. Never issue a repair
patch from the starter's old edit handle or in parallel with the replacement.
If the readback needs a broad correction, use one complete `replace_file` with
the fresh readback handle rather than a speculative multi-operation patch.

If the user explicitly asks to build an AI trading team but does not name a
universe, do not stop for a universe clarification. Use a small, liquid,
diversified ETF universe such as SPY, QQQ, IWM, TLT, and GLD as the first
practical default, state that choice in the saved strategy description, and
continue through implementation and validation. Ask only when a missing choice
would make the requested build unsafe or impossible.

When saving `rules.json`, use the current human-readable Rules contract rather
than legacy `text`/`enabled` objects. Each rule needs `id`, `status: "active"`,
`raw_quote`, `interpretation`, `source`, `created_by`, `last_edited_by`, and
`edit_history`. Read `strategy-rules` before creating that file and validate the
whole JSON object before the first file call.
Immediately before each Rules write, call `list_files` on the latest saved
revision, including when a `main.py` edit followed an earlier Rules save.
Choose the write operation from that current inventory: for an existing
`rules.json`, read it and use `replace_file` with its fresh edit handle; only
an absent path may use `create_file`. Do not reuse the initial empty-workspace
listing to choose a later write operation.
Before finishing, compare the final saved code and Rules with the customer's
request, not with each other alone. Correct unrequested exceptions; never rewrite
Rules to ratify them. Claim backtest/live entrypoints only when their saved
branches exist; source readiness is not execution proof.
Each file write creates a revision of the whole workspace and preserves the
other files. After a successful `create_file`, that path exists in subsequent
revisions unless it was explicitly deleted. Editing `main.py` does not remove
an existing Rules or helper file. To change a file you already created, read
it from the latest revision and use `replace_file` or `patch_file` with its
fresh edit handle; do not call `create_file` again. A listing taken before the
creation no longer establishes that the path is missing.

Saving `main.py` does not create `rules.json`. Carry the returned path inventory
forward when saving the sibling Rules file: an absent path still requires
`create_file`, not `replace_file` with an empty handle. Never send an empty or invented `editHandle`.
For an existing Rules file, first read that exact path at the latest revision
and copy its returned handle; a `main.py` handle cannot authorize a Rules edit.
After the Rules save, read back both files from its returned revision and check
that the saved role prompts and Rules agree on the requested decision windows,
trade economics and responsibilities. Do not acknowledge a known saved-code/prompt mismatch as remaining work
when the authorized correction is available: correct that mismatch, read back
the final coherent revision, and then start validation.

If a new AI trading-team build uses `patch_file` anyway and the readback is
partial, truncated, tail-only, missing imports, missing the strategy class,
missing the agent/team implementation, or otherwise not a complete executable
`main.py`, the build is not saved correctly even if the patch returned a revision
id. Immediately call `replace_file` with the complete AI-team implementation,
read that replacement back, and only then start validation or final-answer.

A `create_strategy` call before a visible plan is only valid if the current
user explicitly asked for an empty workspace/import/copy with no implementation
or validation work. For normal AI-team builds, no visible plan means the build
workflow is incomplete even if code and validation tools later run.

## AI-owned decision contract

For ordinary new automation and when the user asks for AI-only, agent-only, no
hybrid logic, or says Python should only create and run the agent, this contract takes
priority over deterministic strategy-building guidance:

- Load this skill. Do not load `lumibot-options-helper`, including for options
  or multi-leg strategies. The agent uses LumiBot's generic built-in market,
  account, options, position, and order tools directly.
- Generate a minimal strategy class with at least one upstream non-trading
  researcher and exactly one terminal trading/risk agent. `on_trading_iteration()`
  runs the upstream agent, passes a bounded evidence packet, then invokes the
  terminal trader. Normal imports and the standard backtest harness are allowed.
- Do not import or instantiate `OptionsHelper`. Do not retrieve chains, select
  contracts, calculate Greeks or prices, size positions, construct orders,
  evaluate entries or exits, parse agent output into trades, or manage positions
  in Python.
- Put only the strategy-specific trading policy in the agent's system prompt:
  objective, valid instruments, entry and exit policy, position and risk limits,
  cadence, and any user-specific constraints. Do not copy generic stock or
  options mechanics into every saved strategy prompt.
  Role ownership is explicit: the trading agent's saved prompt requires fresh
  account/position/open-order, exact-contract, executable-price, liquidity and
  risk evidence immediately before action, preserves the requested atomic risk
  structure, and verifies the returned broker outcome after submission before
  claiming execution. Refer to runtime skills for the exact workflow;
  an upstream researcher's instructions do not assign the trader's obligations.
- Preserve the user's package orientation and opening cash flow in both the
  saved role policy and active Rules: net debit and net credit are different
  requested structures. An example's default orientation never overrides the
  user's long/short mandate. Keep contract selection and order construction
  agent-owned; Python does not translate those directions into trades.
- LumiBot exposes its built-in `stock-trading` and `options-trading` skills to
  every agent through ADK `SkillToolset`. The LumiBot runtime instructs the
  trading agent to load the matching skill when an asset becomes relevant. The
  BotSpot builder does not need to predict the asset class. A broad agent may
  decide to trade an option during its run and then load `options-trading`
  itself before acting.
- Generic chain inspection, exact-contract validation, Greeks and liquidity,
  multi-leg construction, signed close sides, current-price readiness, pending
  order reconciliation, atomic submission, and post-submit verification belong
  to those LumiBot runtime skills and built-in tool descriptions. They do not
  belong in the saved strategy system prompt.
- Default new trading agents to the model marked (default) in the CURRENT AI
  MODELS table at the end of the system prompt unless the user selects another
  model. Write its model family (the id without version numbers and vendor word),
  never a dated id: bots always run the family's newest model.
- Do not simplify a complex multi-leg request into a single-leg or deterministic
  shortcut.

Minimal AI-owned trading shape:

```python
from pathlib import Path

from lumibot.strategies.strategy import Strategy


class AIOnlyOptionsStrategy(Strategy):
    def initialize(self):
        self.sleeptime = "1D"
        self.agents.create(
            name="researcher",
            model="<default model id from CURRENT AI MODELS>",
            allow_trading=False,
            system_prompt="""Research the setup and return a bounded evidence packet. Never trade.""",
            rules_path=Path(__file__).with_name("rules.json"),
        )
        self.agents.create(
            name="risk_trader",
            model="<default model id from CURRENT AI MODELS>",
            allow_trading=True,
            system_prompt=(
                "You are the only agent that trades, and you own risk. Read the research, decide, "
                "and place or skip the orders yourself. Independently refresh current account "
                "state, positions and open orders immediately before acting; revalidate exact "
                "contracts, executable prices, liquidity and risk. Preserve the requested atomic "
                "structure. Inspect the actual returned order status and resulting positions "
                "before claiming execution. Invest at most available cash minus fees and "
                "pending obligations. Preserve the customer's exposure constraints and "
                "control correlated leverage. Sell a losing position when its thesis fails."
            ),
            rules_path=Path(__file__).with_name("rules.json"),
        )

    def on_trading_iteration(self):
        context = {"current_datetime": self.get_datetime().isoformat()}
        research = self.agents["researcher"].run(
            task_prompt="Research one strategy cycle and return a bounded evidence packet.",
            context=context,
        )
        self.agents["risk_trader"].run(
            task_prompt="Revalidate the evidence, manage risk, and execute or hold.",
            context={**context, "research": research.summary},
        )
```

BotSpot's canonical `rules.json` belongs beside `main.py`. Pass it through
`rules_path` so LumiBot reloads and injects active rules before every agent call.
For an AI-team first build, include `rules_path` in the first complete `main.py` replacement before saving `rules.json`. The Rules write then becomes the newest
whole-strategy revision; do not return to patch `main.py` merely to add the
binding that should have been present in the initial replacement.
Do not serialize the rule ledger into the system prompt. Disabled, deleted, and
audit-only entries are not active runtime instructions.

When building an explicit AI-only iron condor, credit spread, ORB, or VWAP
strategy, also load:

- `references/ai-only-scaffolds.md` for parameterized prompt scaffolds;
- `references/ai-only-order-verification.md` for post-submit self-checks.

For a parameterized AI iron condor, preserve its opening direction: for a
long/net-debit condor, buy the inner put and call and sell the outer put and call;
the short/net-credit condor uses the opposite legs. Buying outer wings and
selling inner options remains a credit structure even if labeled long or debit.
Read back the saved policy and Rules and correct any contradictory leg directions
before validation. Put wing width, relevant leg delta, DTE window, an appropriate
debit ceiling or credit floor, profit-take, stop-loss, max contracts, roll policy,
and exposure limits in the agent prompt or run context. The LumiBot
runtime skill supplies the reusable chain, leg, atomic-order, and verification
workflow. Do not duplicate that workflow in the saved prompt, Python, or
`OptionsHelper`.

For AI-only ORB and VWAP, choose a cadence that can observe the requested setup
without needless model calls. Hourly agent decisions may still analyze minute
bars. Keep Python minimal and put opening-range or session-VWAP policy entirely
in the agent prompt. The runtime `stock-trading` skill owns reusable evidence,
order, pending-order, and verification mechanics.

## Critical Order-Readiness Contract

When editing an existing AI trading team, investment committee, or saved
strategy that uses ``self.agents.create`` because the user mentions blind
orders, order readiness, safe order placement, or letting the AI place trades
safely, rely on the current LumiBot runtime skills for the reusable readiness
and verification sequence. Avoid copying that sequence into every strategy
prompt. Keep only user-specific readiness constraints in the policy. Load
`references/ai-only-order-verification.md` to audit the runtime boundary and to
identify whether the saved strategy is incorrectly duplicating generic
mechanics in Python or prompt text.

If the edited strategy has no successful filled-trade backtest yet, or the
current workflow context says this is first-cycle validation, the saved-code
readback is not completion. Start a fresh validation backtest on the newest
revision and record the external wait before final-answering, unless the user
explicitly disabled automatic backtests or a real blocker appears.

When the user asks for an AI trading team, AI investment committee, pod
structure, Ray Dalio/Buffett/Ackman/Citadel-style AI team, or multiple AI roles
that debate before trading, load:

- `references/ai-trading-teams.md` for the team-building contract;
- `references/ai-trading-team-examples.md` for example shapes.

For a new AI trading-team build, code generation is not complete after
`create_strategy`, `replace_file`, or readback. After the saved readback,
start the first validation backtest on the newest revision unless the user
explicitly disabled automatic backtests or a real tool blocker prevents it. If
the plan tool rejects or the visible plan is stale, fix the plan or continue to
the validation action; do not final-answer that the build is saved while
validation has not started.

For a new AI trading-team first build, do not call `saved_env_vars(action="list")` as a
precondition for the initial smoke backtest unless the current user explicitly
asked to use or diagnose a saved key. Empty saved-key inventory is not a blocker
before validation starts. Call `start_backtest` on the newest saved revision and
handle any actual failed start result from that tool.

Do not call `set_runtime_secret_requirements` as a prerequisite for that first
validation run. Strategy code and revision analysis own runtime-secret
requirements. After saved-code readback and the implementation-to-launch plan
handoff above, call `start_backtest` directly; treat only its actual result as validation
evidence. A missing scope or failure
from a secret-metadata tool is not permission to skip the required start.

For a new AI trading-team build, use the full first-build flow from
`strategy-building-core`: create/maintain the visible plan, create the neutral
workspace, read the returned `strategyId`/`revisionId`, replace
`main.py` with the real AI-team implementation, read back the new edited
revision, then start validation. A `create_strategy` result with
`workspaceStatus="neutral_starter"` is not implemented code. Do not call
`start_backtest` from that neutral starter revision, and do not treat a plain
starter `get_file` read as a saved-code readback.

For this attached workspace, omit optional strategy/revision IDs on supported
file tools, including `create_file(path="rules.json", ...)`: attachment follows
the latest successful write. Use the fresh file edit handle where required.
For `start_backtest`, or an explicit historical/different target, copy only the
complete exact IDs required by that tool from its latest authoritative result.
Never manually reconstruct a UUID. A write to `rules.json` also advances the
whole strategy revision; read back the final active revision before validation.

When the first permitted trade is on the requested backtest's first date and it
depends on historical bars or option quotes, start validation with one prior relevant market session
when the product's date range allows it. Keep the saved
strategy gated to the user's actual eligibility window and describe the earlier
session as data warmup, not an extra trading day. If the requested start cannot
be extended, preserve missing first-day evidence as missing rather than moving
an exact trade to a later date.

For run-only AI trading-team requests that mention a saved Gemini key, the
required sequence is: load this skill, call `saved_env_vars(action="list")`, select/rely
on saved metadata containing `GEMINI_API_KEY`, then call `start_backtest` for
the requested window. If `start_backtest` fails immediately with missing runtime
secrets, invalid/missing key metadata, or another fixable saved-secret issue,
that failed call is not a running backtest. Inspect saved env-var metadata,
correct the request when possible, and retry once before final-answering. Only
a later `start_backtest` result with a real backtest id and external wait may
be described as waiting/running.

For AI trading-team revision checks asking whether saved environment variables
are required, inspect the saved code first with `get_file` and identify the
requested credential mode. Ordinary BotSpot-managed inference does not require
a saved personal provider key, even when the selected model is Gemini, OpenAI,
Anthropic, or xAI. Explicit BYOK/local execution does require the matching
provider key even if the code does not directly read `os.environ`. Availability
tools such as `saved_env_vars(action="list")` show what the user has saved; they do not
prove either credential mode. Do not final-answer with "I can inspect the code
next" when the current request is already asking you to check the revision.

For AI trading-team key diagnosis on a failed backtest, do not scrape logs as
the primary key source. Use `list_backtests` to find the run and
`backtest_status` to inspect attached saved env-var set metadata. Report only
safe metadata such as env-var set id, display name, key names, and status; never
print raw key values or delete/disable keys. Do not final-answer after
`list_backtests` alone, even if it includes `runtimeSecrets`; call
`backtest_status` for the exact chosen backtest id first.

Funding follows execution location and the user's choice. On BotSpot, catalog models use managed AI credits without personal provider keys; the start tool's missing-secrets list is authoritative. For explicitly local/self-hosted Login with ChatGPT, use the same supported OpenAI model through ``chatgpt/<native-model-id>`` (the model id from the catalog), preserve the selected effort, and verify its local connection. Standalone ``openai/...`` requires API funding; it is not ChatGPT subscription funding. Never substitute an API key when the user chose their subscription. Do not promise hosted ChatGPT access without returned readiness. Before finishing, read back the saved model declarations and check them against the requested funding route.

Choosing a model: take model identities from the CURRENT AI MODELS table at the end
of the system prompt (the BotSpot AI model picker, with each model's price and
benchmark score). Unless the user picks one, write the model marked (default)
and recommend it; the table, not this skill, says which model that is today and
how the others compare on score and price. GPT-3.5, GPT-4, GPT-4 Turbo and GPT-4o are extremely old; never
choose them yourself, and avoid any model that is not in the table. If the user
insists on an older model, even if they say they know it is old, push back once
in your final answer (one sentence: it is old, and name the model you recommend
from the table), then use exactly the model they named without waiting for
another confirmation. Never refuse an older model.

Ordinary non-Gemini provider ids use LiteLLM; ``chatgpt/...`` uses LumiBot's subscription transport. Replay keys include the model id, so changing providers cannot reuse another model's answers.

Use AI agents when:

- The user wants an AI to decide what to trade based on news, economic data, or market conditions
- The user wants non-deterministic trading where the AI reasons about evidence before acting
- The user describes a strategy in natural language like "buy stocks with strong momentum" or "allocate based on macro conditions"

For macro AI-agent strategies such as Ray Dalio-style allocation, Citadel-style
sector pods, Buffett value selection, or multi-agent investment committees,
make the evidence tools explicit:

- If the strategy should reason from news, rely on the built-in `alpaca_news`
  tool (on by default when Alpaca news credentials exist). Missing credentials
  never block the build: save and validate the strategy, and say once which
  saved key adds news.
- If the strategy should reason from macroeconomic data, rely on LumiBot's
  built-in FRED tool (on by default when `FRED_API_KEY` is configured — no
  custom `urllib` wrapper needed; say once in your reply that `FRED_API_KEY`
  enables FRED data). Only add an `@agent_tool` for a non-built-in macro
  provider such as Alpha Vantage (`ALPHAVANTAGE_API_KEY`) when requested.
- Tell the agent prompt which evidence sources to inspect before trading:
  prices/positions, news headlines/articles, macro indicators, and risk regime.
- Keep the trading agent responsible for the final order decision, but require
  it to cite or summarize which upstream agent advice it accepted, rejected, and
  why. This makes `agent_detail.parquet` useful for later analysis.
- If tools are omitted for cost or first-smoke speed, say that in the strategy
  description and test a variant later instead of pretending the tool exists.

Retain Python-owned execution when explicitly chosen, when editing an existing
Python strategy without conversion authorization, or when the user chooses it
for latency or inference-cost requirements. When the customer explicitly chose Python-owned
orders for a new build, follow convention 9 above, including its one-sentence
recommendation in the final reply. Rules expressible as if/else and
precise indicator thresholds point to plain Python unless the strategy
also needs judgment or outside information (see `strategy-building-core`).

Historical AI testing records the model, Rules revision, configuration and
source limitations. Keep the researcher's web and document tools available in
backtests; `is_backtesting` alone is not a reason to disable `allow_network`.
Prefer sources dated on or before the simulated decision. Exclude known future
information. Missing original publication timestamps or vintage metadata do
not automatically disqualify all research: use reasonable date approximations
when supported, describe the evidence and uncertainty, and never claim exact
point-in-time fidelity or relabel current news as historical evidence. Replaying
recorded decisions tests that trajectory; fresh model decisions may differ and
incur new inference cost. A valid holiday,
missing-evidence or no-signal hold is not a failure requiring a manufactured
trade. Never change quantities, signals or budgets just to obtain a smoke fill.

First-cycle backtest rule:
- Keep the first AI-owned backtest short: about a week for ordinary daily decisions, or one to two completed sessions when the selected model or cadence makes it expensive. Explain the chosen window and credit implications. A user who explicitly selected the model and asked to start validation has already made that choice: proceed within that scope without demanding the same approval again. Ask only for a genuinely missing spending choice or an actual credit/entitlement requirement returned by the tool. Never switch models or reasoning to reduce cost without permission.
- Do not call the LLM on every smoke iteration before the first filled trade; keep the first revision practical by limiting the AI call cadence, universe, and prompt size while preserving the AI decision path.
- Preserve the user's AI-agent live behavior, but make the first revision practical: use exactly one trading-enabled terminal risk/trader and at least one compact non-trading upstream researcher; keep a tiny supported universe, bounded setup packet, and short prompts so the normal agent path can place a real order during the first AI-owned test. Use simple risk controls only when the user did not reject them; when the user asked for a fully unrestricted trader or explicitly rejected risk caps, do not invent conservative risk caps.
- Do not add an unrelated deterministic `self.is_backtesting` order that bypasses the AI-agent decision path. If the LLM path is too slow, reduce agent count, reduce universe size, cache/limit evidence, or simplify the final agent prompt instead of adding a fake proof trade.
- Run the normal agent decision path before date gates, contest-window gates, market-session gates, or strict filters that can return early. Otherwise the first-cycle strategy exists in code but never executes.
- Explain any first-revision simplifications in the description; later revisions can tighten the requested AI-agent decision flow.
- If a rescue backtest is timing out or spending most of its time inside agent calls, refine by simplifying the agent path and universe instead of adding more AI-agent roles or a bypass trade.
- For an explicit AI-only request, never simplify by adding Python-owned data,
  selection, sizing, order, or management logic. Keep the class minimal and
  refine only the complete agent prompt or generic built-in tool descriptions.

Core imports
------------

```python
from lumibot.components.agents import BuiltinTools, MCPServer, agent_tool
```

How to create an agent
----------------------

Preserve the user's explicit reasoning setting with `reasoning_effort` on each
`self.agents.create(...)`, alongside `default_model`, using the current model
catalog's supported values. Reasoning belongs in executable configuration;
mentioning it only in prose or Rules does not set it. Do not invent another
parameter or silently omit the setting. A managed gateway settings rejection
requires runtime/configuration diagnosis, not removing a supported user choice.

Create the agent once in ``initialize()``. The system prompt owns the complete
strategy policy, but it must not restate generic stock, options, or order-tool
mechanics already supplied by LumiBot runtime skills. All built-in tools
(positions, portfolio, prices, options, orders, DuckDB) and built-in runtime
skills are included automatically, even when you add custom tools or MCP
servers.

The PRIMARY pattern for adding external data is ``@agent_tool`` when the user names a real provider/API, uploads reference code, or explicitly asks for a custom integration. Do not invent placeholder APIs, generic NewsAPI calls, fake URLs, or new API-key requirements to satisfy broad requests like "give it news" or "give it more tools".

For market news, prefer LumiBot's built-in BYOK Alpaca/Benzinga tool instead of inventing a custom news API:

```python
tools=[BuiltinTools.news.alpaca_news()]
```

The tool uses the active Alpaca broker credentials when the broker connection is Alpaca. When the active broker is not Alpaca, use the news-specific BYOK env vars ``ALPACA_NEWS_API_KEY`` / ``ALPACA_NEWS_API_SECRET``. Do not tell users to set generic Alpaca broker env vars just to unlock news; generic Alpaca broker credentials are intentionally separate so news access does not confuse broker selection for Tradier, IBKR, or other brokers. It retrieves historical or live news by symbol/date window, not keyword search. Teach the agent to scan first with ``include_content=False``. Use ``limit=10`` to ``20`` for focused single-symbol checks and ``limit=30`` to ``50`` for broad market or sector scans. If a story matters, call again for the same or narrower window with ``include_content=True`` and usually ``exclude_contentless=True`` to read the full article. If ``next_page_token`` is returned and the first page is not enough, call again with ``page_token``. Full article content is not truncated unless ``content_max_chars`` is explicitly set. In backtests, the tool clamps future ``end`` timestamps to the simulated datetime and returns ``lookahead_clamped`` so the agent can avoid look-ahead bias.

For broad or sparse news searches, use ETF proxies rather than random tickers: broad market ``SPY,QQQ,DIA,IWM``; tech/AI/semis ``QQQ,XLK,SMH``; financials/banks ``XLF,KRE``; energy/oil ``XLE,USO``; healthcare/biotech ``XLV,XBI``; rates/bonds ``TLT,IEF,SHY``; gold/commodities ``GLD,SLV,DBC``. Do not trade from a single weak article; compare several articles and their timestamps.

For strict minimal AI-agent requests (for example: "only AI", "no watchlist", "no indicators", "minimal on_trading_iteration", "just tell it to make money"), do not add custom tools, REST calls, trace logging, or result-summary logging. Use built-in agent tools only and keep ``on_trading_iteration`` to the agent call.

```python
import os
import requests
from lumibot.components.agents import agent_tool

@agent_tool(
    name="get_economic_indicator",
    description="Fetch a US economic indicator (e.g. REAL_GDP, FEDERAL_FUNDS_RATE, CPI).",
)
def get_economic_indicator(self, indicator: str) -> dict:
    '''Fetch a US economic indicator value.

    Args:
        indicator: The indicator function name (e.g. REAL_GDP, CPI, FEDERAL_FUNDS_RATE).

    Returns:
        A dict with the indicator data from the API.
    '''
    resp = requests.get("https://www.alphavantage.co/query", params={
        "function": indicator, "apikey": os.environ.get("ALPHAVANTAGE_API_KEY")
    }, timeout=15)
    return resp.json()

def initialize(self):
    self.agents.create(
        name="research",
        system_prompt=(
            "Use economic data to decide whether capital should be in "
            "TQQQ or a defensive asset like SHV. This is a binary allocator."
        ),
        tools=[self.get_economic_indicator],
    )
```

How ``@agent_tool`` works
-------------------------

Decorate any strategy method with ``@agent_tool``. The decorator:
- Registers the function as a tool the agent can call
- **Auto-includes the function's source code** in the tool description sent to the model, so the agent understands exactly what the tool does
- Uses the function's type hints and docstring to build the tool schema

Always write Google-style docstrings with an ``Args`` section for every ``@agent_tool`` function. This is critical because the docstring becomes part of the tool description the agent sees.

```python
@agent_tool(
    name="get_watchlist_bias",
    description="Return a structured bias payload for one symbol.",
)
def get_watchlist_bias(self, symbol: str) -> dict:
    '''Look up the current bias for a symbol from the watchlist.

    Args:
        symbol: The ticker symbol to look up (e.g. AAPL, MSFT).

    Returns:
        A dict with symbol and bias keys.
    '''
    return {"symbol": symbol, "bias": "neutral"}
```

Then pass the decorated method in ``tools=[...]``:

```python
self.agents.create(
    name="research",
    system_prompt="...",
    tools=[self.get_watchlist_bias],
)
```

Built-in tools are ALWAYS included automatically, even when you pass a ``tools`` list. Your custom tools are added alongside the built-in ones.

How to run an agent
-------------------

```python
def on_trading_iteration(self):
    result = self.agents["research"].run()
```

``AgentRunResult`` fields
-------------------------

- ``result.summary``: short final summary from the agent
- ``result.text``: concatenated text output
- ``result.cache_hit``: whether the result came from replay cache during backtesting
- ``result.warning_messages``: list of observability warnings
- ``result.tool_calls``: structured tool-call trace events
- ``result.tool_results``: structured tool-result trace events
- ``result.payload``: trace metadata, including ``trace_path`` when available. It is run bookkeeping, never the answer.
- ``result.parsed``: the validated structured answer when ``output_schema`` is set (LumiBot 4.6.5+)
- ``result.parse_error``: why the answer did not match ``output_schema`` (``None`` when it did)

```python
trace_path = (result.payload or {}).get("trace_path")
if trace_path:
    self.log_message(f"Agent trace saved to {trace_path}", color="blue")
```

Structured answers (LumiBot 4.6.5+)
-----------------------------------

Optional, rarely needed. By default agents talk to each other in plain language
and the trading agent places trades itself. Only when Python code must read an
agent's answer (a research-only report the user wants as data, or a hybrid
strategy where the user asked for a deterministic execution layer), give the
agent an ``output_schema`` and read ``result.parsed``. Never
parse ``result.summary`` or ``result.text`` with string searches or regexes, and
never treat ``result.payload`` as the answer. LumiBot tells the model the exact
format, strips markdown code fences, validates the JSON, and returns ``None``
plus ``result.parse_error`` when the answer does not match. Agent-owned trading
still submits orders through the agent's own tools; ``output_schema`` does not
change that rule.

```python
VERDICT = {
    "type": "object",
    "properties": {
        "symbol": {"type": "string"},
        "verdict": {"type": "string", "enum": ["PASS", "VETO"]},
        "confidence": {"type": "string", "enum": ["LOW", "MEDIUM", "HIGH"]},
        "reason": {"type": "string"},
    },
    "required": ["symbol", "verdict", "confidence", "reason"],
}

self.agents.create(
    name="analyst",
    default_model="<default model id from CURRENT AI MODELS>",
    system_prompt="Review one stock and give a PASS or VETO verdict.",
    output_schema=VERDICT,
)

result = self.agents["analyst"].run(task_prompt=f"Review {symbol}.")
if result.parsed is None:
    self.log_message(f"{symbol}: no usable verdict ({result.parse_error})", color="red")
else:
    self.vars.verdicts[symbol] = result.parsed
```

A pydantic ``BaseModel`` class also works as ``output_schema``; then
``result.parsed`` is an instance of that model.

Leave ``max_output_tokens`` unset. By default LumiBot sends no output length, so
the model answers as long as it needs (Anthropic models get their real limit
because Anthropic requires one). Set it only when the user explicitly asks to
cap answer length; LumiBot caps any value at the model's real limit.

Rate limits and skipped bars (LumiBot 4.6.5+): a provider rate limit (HTTP 429)
is retried up to 6 times, waiting for the provider's Retry-After. If a backtest
bar still has no AI decision, the backtest says so: the log shows
``BACKTEST INCOMPLETE``, the parameters show ``agent_<name>_skipped_runs``, and
``settings.json`` has ``agent_health`` with ``complete: false``. When explaining
backtest results, check ``agent_health`` before trusting the numbers.

Using MCP servers (optional, advanced)
--------------------------------------

MCP servers connect external data sources (news, economic data, research, etc.) to the agent via a hosted URL. ``@agent_tool`` is the recommended primary pattern, but MCP servers are available when you need a pre-built hosted service.

```python
from lumibot.components.agents import MCPServer

MCPServer(
    name="my-data-source",
    url="https://my-mcp-server.example.com/mcp?api_key=...",
    exposed_tools=["tool_a", "tool_b"],
    timeout_seconds=120,
)
```

Pass MCP servers via ``mcp_servers=[...]`` in ``self.agents.create(...)``. Built-in tools are always included alongside MCP tools.

Key rules
---------

- ``@agent_tool`` is the PRIMARY pattern for adding external data sources only when the user names a real provider/API, uploads reference code, or explicitly asks for a custom integration. Do not invent generic news APIs, placeholder URLs, or new API-key requirements.
- Always write Google-style docstrings with an ``Args`` section for ``@agent_tool`` functions. The source code and docstring are auto-included in the tool description.
- Built-in tools are ALWAYS included automatically, even when you pass custom ``tools`` or ``mcp_servers``.
- System prompts should be concise for simple agents and complete about the
  user's strategy policy for complex AI-only strategies. The runtime skills own
  generic data, execution, duplicate-prevention, and verification mechanics.
- Do not duplicate generic readiness call sequences in a new saved prompt.
  LumiBot's matching runtime skill and built-in tool descriptions require fresh
  evidence, reconcile pending orders, and verify submissions. Keep extra prompt
  instructions only when they express a user-specific policy.
- Create the agent once in ``initialize()``. Do not recreate it every iteration.
- Keep ``on_trading_iteration`` thin. Usually it should only call ``self.agents["name"].run(...)``. Carry the prior ``result.summary`` in ``self.vars`` when the customer requests next-day thesis memory; avoid extra chat logging.
- Do not add indicators, watchlists, fallback rules, manual order orchestration, markers, lines, or extra logging around an AI-agent strategy unless the user explicitly asks for them.
- For agent-owned trading, the final trading-enabled agent inspects broker state
  and submits orders itself through LumiBot tools. The strategy must not parse
  the agent summary and then call ``get_cash()``, ``get_last_price()``,
  ``create_order()``, or ``submit_order()``. Use a deterministic Python
  execution layer only when the user explicitly asks for rules-based or hybrid
  execution.
- Explicit self-hosted API funding needs the selected provider's own key.
  Local ``chatgpt/...`` uses its separately connected ChatGPT plan without an
  API key. BotSpot-managed inference uses platform credits, not personal keys.
