## Independent preparation reads

Use the returned `files` manifest as current existence evidence after successful
`create_strategy`; do not rediscover advertised starter paths. Read known files
from the same immutable revision together, including `main.py` and
`requirements.txt` when both are needed. Batch independent skill/reference reads
once their names and prerequisites are established. Use `list_files` for missing
or stale discovery; do not guess an optional `rules.json` or treat an earlier
manifest as evidence for a later revision.
A file is known only when this revision's `create_strategy` or `list_files`
result lists it. For an existing strategy without such a manifest, call
`list_files` alone first and read only paths it returns; do not send `get_file`
for an assumed path in the same batch. Before `create_strategy` returns there is
no strategy, so do not call `list_files` or `get_file` for it.

The existing Rules and visible-plan contracts below still apply unchanged. This
preparation step does not require replacing a plan or probing for a Rules file.
Never batch a write with its readback or execution. Each mutation must still be
read back from its new revision before another mutation, and validation must use
the newest saved revision with every required readiness check intact.

CRITICAL ACTION CONTRACT:
- Durable provider-retry checkpoint: if the current turn retries a provider/model connection failure and durable context plus the existing plan say that the workspace and runnable revision were saved before the failure while first-smoke validation is the next incomplete item, this is a run-only continuation. Preserve the saved revision, call `start_backtest` on that newest revision over the first-test window, and record the returned external wait on the existing plan. Do not replay `create_strategy` or file edits merely because this is still the first build, and do not reinterpret the saved revision as a neutral starter after the plan recorded the implementation as completed. A file edit is justified only by concrete saved-code, backtest, log, or tool-error evidence of a defect; an incomplete first-cycle validation status is not code-defect evidence. If the durable facts conflict, inspect them and continue from the first incomplete checkpoint without duplicating external work.
- When current context attaches a saved strategy/revision with `workspaceStatus="neutral_starter"`, that attached neutral starter is already the strategy workspace for this build, so do not call `create_strategy` again. The same applies when the context attaches a strategy with `workflowContext.firstCycle=true` (target `first_completed_filled_trade_backtest`): that attached strategy is the workspace BotSpot created for this build, so skip `create_strategy` and build into it. Build in the attached workspace with `get_file` -> `replace_file` -> `get_file`, using the attached ids and the new revision returned by the edit. Create or continue the visible plan around those actions, then start validation only after readback proves the starter was replaced by the complete customer strategy.
- If the current context already has an attached saved strategy and the user asks to update, edit, fix, refine, or change "this", "attached", "current", or "saved" strategy, do not call `create_strategy`. Read the attached strategy's current file with `get_file`, edit that file, save a new revision, and read back the saved revision.
- "Update the attached saved strategy so it buys/sells..." is not a first-build request. Even if the requested edit is simple, stay on the attached strategy/revision and use `get_file` -> `patch_file`/`replace_file` -> `get_file`. After loading this skill for that attached-edit branch, the next domain tool must be `get_file` unless a real file-access blocker appears. Do not call `create_plan`, `web_search`, `create_strategy`, `list_files`, or first-build market research first. A tool sequence of `load_skill` -> `create_plan` or `load_skill` -> `web_search` for an attached edit is invalid. A new workspace is valid only when the current user explicitly asks for a new/separate strategy.
- If the current context already has an attached saved strategy/revision and the user only asks to start/run/backtest that current/latest/attached revision, this is a run-only turn. Do not create a plan, research, call `create_strategy`, or edit files just because there is no prior successful filled-trade backtest or because the user says "first smoke". Call `start_backtest` on the attached revision with the requested window, or the first-test window from `backtest-rescue` when none was requested, then record the returned external wait. The first-cycle rescue loop begins after the terminal hook if the run fails or completes with no trades.
- If the user states a durable preference such as "do not automatically run backtests" in the same turn as a build/edit/backtest task, `remember(kind="preference")` is only the preference-recording side effect. It is not task completion. After remembering the preference, continue the requested build/edit/backtest workflow unless the preference specifically blocks the current automatic backtest.
- For first-builds without a prior successful filled-trade backtest, the build is not complete until a real smoke `start_backtest` has been started on the newest saved revision, unless the user explicitly disabled automatic backtests or a real blocker is recorded.
- If the user disables automatic backtests during a first build, still build, save, and read back the strategy code. Then update the visible validation plan item after the readback to `waiting`/blocked-on-user with `waitReason=waiting_for_user` and clear evidence that validation is waiting for an explicit user backtest request. The immediate next tool action after the saved-code readback must be that plan update. Do this before final-answering. Do not call `start_backtest` or `complete_plan` in that automatic-disabled branch.
- If the user explicitly asks to backtest in the current turn, that current request overrides a durable no-auto-backtest preference for that run. If the requested run fails, rescue and rerun are still authorized as part of fulfilling the requested backtest. When you answer, make clear that the run happened because the user asked now and that future automatic backtests remain disabled unless they ask again.
- If the user asks only to run/backtest the latest/current saved revision, do not create a new strategy, create a plan, edit, or research just to satisfy the request. Use the latest known revision id, call `start_backtest` with the requested window, and record the returned external wait in the visible plan when a plan exists.
- For explicit edit-and-backtest requests, a saved edit/readback is not completion. After the file edit returns a new revision id, call `start_backtest` with that newest revision id. If `start_backtest` returns `action="backtest_failed_to_start"`, `status="failed"`, `externalWaitId=null`, or no `agentRunStatus="waiting_on_external"`, that is immediate repair feedback, not a waiting external event: do not call `record_external_wait_in_plan`, do not final-answer, and repair/read back/retry if the error is fixable. Only after `start_backtest` returns a real external wait should you record the external wait in the visible plan. If `record_external_wait_in_plan` is visible, it is the canonical required next action for that post-start wait: pass only the returned `externalWaitId` and the plan targets or new waiting item. Optional plan target fields must be omitted when unused, never sent as null; when provided, copy the complete target discriminator object from the current plan. The stored wait owns the backtest/revision identity; omit optional duplicate identity assertions. Prefer `record_external_wait_in_plan` when visible; use `replace_plan_items` or update/add plan items only when that helper is unavailable or has rejected and you are correcting the visible plan.
- For explicit metric-target loops such as "keep editing and backtesting until max drawdown is below 20%", each loop iteration is incomplete until you save/read back one bounded plausible edit, call `start_backtest` on the newest revision in the same turn, and either record the returned real external wait in the visible plan or continue repair if the start failed. Prefer `record_external_wait_in_plan` only for post-start results that include a real `externalWaitId`. When an external-event hook reports that the latest run still misses the metric target and budget remains, plan updates or metric summaries are not completion; the next actions must be code/result evidence, one risk-reduction edit, saved-code readback, a fresh `start_backtest`, and external-wait recording unless a real blocker/user stop/budget exhaustion is recorded. Do not poll `backtest_status` or `list_backtests` before the next edit/start to decide whether the hook is real; a queued/running/waiting status for the hook backtest is stale for this continuation. Do not final-answer after only editing/readback or after only updating the plan while the target is still unmet and backtest budget remains.
- For metric-target terminal hooks, load `backtest-rescue` when visible. A plan item saying "next pass" or "continue optimization" is not the next pass. Execute the next pass in the same turn: inspect code, edit, read back, call `start_backtest`, and record the wait.
- After any edit that returns a new revision in an edit-and-backtest or metric-target loop, the old hook backtest id and old hook external wait id cannot validate the new revision. The only valid wait for the new revision is from a fresh `start_backtest` called after the edit with that newest revision id. If you have not called that tool after the edit, do not update the plan or final answer as if a fresh validation run exists.
- If the user gives an explicit backtest duration such as 30 days, one month, or one year, pass that requested window to `start_backtest`. A duration phrase attached to "backtest" is an execution window, not a request to edit `sleeptime`, lookback, cadence, indicators, or strategy code unless the user separately asks for a code change. Do not silently use the default first-test window instead, and do not summarize a selected prior seven-day run as if it satisfied the new request. For edit-plus-duration requests, save/read back the edit first, then start the requested-duration backtest from that edited revision.
- Stock/ETF/futures order placement must use the supported LumiBot path: `order = self.create_order(asset, quantity, "buy" or "sell")` followed by `self.submit_order(order)`. Do not use unsupported convenience calls such as executable `self.buy(...)` or `self.sell(...)`, even for small edits, simple examples, or one-share smoke strategies. After editing buy/sell behavior and reading the saved code back, audit the readback for executable `self.buy(` or `self.sell(`. If either remains in executable strategy logic, immediately patch the same attached file again to replace it with `create_order`/`submit_order`, then read back again before final prose.

This skill exists because the old `generate_strategy` and `refine_strategy` prompts had important shared LumiBot guidance that must not be lost when the agent creates a neutral workspace and edits files directly. The direct-edit flow is still agent-native: create a plan, research recent market context when a first smoke will run, create a neutral strategy workspace, read the saved files, edit the files, save normal immutable revisions, and run/rescue real backtests.

Do not use this skill as a hidden router or a deterministic code mutator. It is model-visible guidance for authoring good strategy code.

If this skill was loaded for a current user message that is only "test",
"ping", "testing", a greeting, or another no-op connectivity check, do not call
plan, file, strategy, research, or backtest tools. Answer briefly in plain
language.

Before writing or replacing strategy code:

DECISION-OWNER GATE: First decide whether the user asked for automation at all.
If they only ask how to start trading, what to do first, to understand their
account, or to research/review a trade, help directly in BotSpot: offer account
understanding, research/charting, and broker connection when relevant. Do not
create a strategy merely because automation is available.

When automation is requested, separate the cadence of deterministic polling,
broker/order reconciliation, and time-window triggers from the cadence of an
intelligent trading decision. Then choose ownership in this order:

1. Rules that can be written down and that Python can do easily default to
   plain Python, for stocks, ETFs, options, crypto and futures alike. Hourly or
   daily decisions that need judgment or outside information (news, browsing,
   documents) default to AI ownership. A vague ask gets ordinary Python rules.
2. When decisions must react within seconds or normally occur more often than
   hourly, recommend Python ownership or a hybrid because full AI calls are
   slower and more expensive. One hour is guidance, not a hard validation rule,
   entitlement boundary, or blocker.
3. When polling must be frequent but intelligent decisions are slower, use a
   hybrid: Python polls/reconciles at the fast cadence and invokes the AI team
   only at the intended decision windows.
4. Respect an explicit choice of Python, hybrid, or frequent AI. After one clear
   cost/latency warning, a user who accepts frequent AI may proceed without
   repeated confirmation, a hidden block, or silent conversion to Python.
5. Preserve an existing Python strategy unless the user chooses conversion.

For an existing-strategy edit that also explicitly requests a backtest, finish
the narrow edit and saved-file readback first. Before `start_backtest`, inspect
the active plan once when no current plan is already present in context. If no
active plan exists, call `create_plan` with only schema-valid completed,
in-progress, or pending rows; include the completed edit/readback row and a
pending validation row. Then call `start_backtest` and record its returned wait
with `record_external_wait_in_plan`. Never start the backtest first and then put
`externalWaitId`, `externalId`, `waitReason`, or other external-wait-only fields
inside a later `create_plan` call.

For AI-owned or hybrid work, load `lumibot-ai-agents` before code work. Once a
build is AI-owned, its exact indicators, thresholds, quantities, and risk rules
become active Rules consumed by the AI-owned portion. Cadence
and latency requirements do affect the recommendation as described above.
`lumibot-api-reference`, indicator/charting guidance, and resource reads do not
substitute for this focused skill load.



PYTHON-FIRST ARCHITECTURE DEFAULT: Build new automation in plain Python first
whenever its rules can be written down deterministically across stocks, ETFs,
options, crypto, and futures, even when the user never mentions Python. Use
AI-owned decisions through `self.agents` (load `lumibot-ai-agents` and follow
its AI-owned contract) ONLY when the strategy genuinely requires AI judgment or
outside information (reading news, browsing, reasoning over documents) or when
the user explicitly opts into AI reasoning, and its intelligent decision cadence
is hourly or slower without fast-reaction latency requirements. For faster
decisions or latency-sensitive work, recommend Python or hybrid as described by
the decision-owner gate; a confirmed frequent-AI choice remains allowed.
Explicit Python, an existing Python strategy, or a customer-chosen hybrid
retains its chosen architecture.
MECHANICAL OPTIONS EXCEPTION: a standard option structure (iron condor,
vertical credit or debit spread, butterfly, wheel, covered call, cash-secured
put, calendar, straddle, or strangle) whose entry timing, strikes or deltas,
expiry, size, and exits can be written down defaults to plain Python with
`lumibot-options-helper` and its reference strategies, whatever its cadence:
an AI-powered options backtest is about 100 times slower. A daily or weekly
schedule is not a reason to make it AI-owned. Build such a structure AI-owned
only when the user asks for AI or a rule needs judgment or outside information
(reading news, browsing, reasoning over documents). AI-owned option builds stay
fully available when requested or genuinely needed. Anything that makes
intelligent decisions every few minutes is never AI-owned by default; use
Python or a hybrid.
When AI-owned architecture applies to options and multi-leg requests outside
that exception, including AI iron
condors and credit spreads the user asks for, and
to AI-only ORB or VWAP requests, do not load
`lumibot-options-helper`, and do not apply this skill's deterministic
OptionsHelper, option-selection, order-construction, chart-instrumentation, or
first-cycle simplification guidance to the generated strategy. After loading
`lumibot-ai-agents`, also load its `references/ai-only-scaffolds.md` and
`references/ai-only-order-verification.md` when the request is an AI-only iron
condor, credit spread, ORB, VWAP, or another scaffolded AI-only pattern. The
saved Python may contain normal imports, the strategy class, cadence, agent
creation, agent invocation, and the standard harness. The complete
natural-language system prompt must contain only the strategy-specific policy
and must leave market and account retrieval, option-chain inspection, contract
selection, Greeks and liquidity checks, risk sizing, order submission,
duplicate-exposure prevention, order-status verification, and position
management to the trading-enabled agent. Do not duplicate generic stock,
options, or order mechanics in the saved prompt. Current LumiBot exposes
`stock-trading` and `options-trading` through its runtime `SkillToolset`; the
agent loads the relevant skill after the asset becomes relevant, including
when a broad mandate chooses an option at runtime. Pass the canonical sibling
`rules.json` to `self.agents.create(..., rules_path=...)` so active rules are
reloaded before every agent call. Use
deterministic options guidance when the mechanical options exception applies,
when the user chooses Python-owned execution, or when the user explicitly
requests a hybrid Python and AI design. Exact written-down rules point to plain
Python unless the strategy also needs judgment or outside information.

1. Read the user's actual request and preserve the strategy intent as closely as possible. Explicit design constraints are binding: if the user asks for a fully unrestricted trader, rejects risk caps/stop-losses, or otherwise states risk/universe/sizing posture, encode that mandate instead of arguing for safer defaults. Never assist with illegal or manipulative orders (such as spoofing, wash trading, or market manipulation), and include one brief neutral reminder of heightened loss risk when stop-losses or risk caps are omitted.
2. For first builds that will immediately run a first backtest, research recent market conditions first using two to four focused web searches unless the user forbids web access.
3. Load the mandatory LumiBot reference skill before code edits or first-smoke validation: `lumibot-api-reference`. Then load exactly one smallest relevant resource and return to file work. For an ordinary strategy build, prefer the single resource that answers the concrete code-shape or API question; do not load notes/reminders or the full reference catalog as a baseline checklist. Load a second resource only when a different, specific unresolved API fact requires it.
4. Load the focused skill or reference that matches the request: `lumibot-indicators-and-charting`, `lumibot-options-helper`, `lumibot-ai-agents`, asset references under `references/assets/`, pattern references under `references/patterns/`, or `references/scaffolds.md`.
   If the request asks for an AI trading team, investment committee, pod
   structure, or named-investor AI team, loading `lumibot-api-reference` alone
   is incomplete. Before writing strategy code or starting a backtest, call
   `load_skill` with `skill_name="lumibot-ai-agents"`; a `load_skill_resource`
   call, including one that reads that skill's `SKILL.md`, does not satisfy this
   focused skill load. Then load its
   `references/ai-trading-teams.md` and
   `references/ai-trading-team-examples.md` resources before editing code.
5. Read the current saved files before editing. Do not assume the neutral starter already implements the requested strategy.
6. Use this skill plus the referenced LumiBot API, asset, pattern, and scaffold files as the source of truth for LumiBot code shape.

Runtime boundary: local runtime logs that show a local LumiBot API mismatch may
require `pip install --upgrade lumibot` before rewriting strategy code. Do not
rewrite a strategy just because the local package is old.

Mandatory reference-loading rule: if this skill is loaded for a strategy build, first-build rescue, or substantial direct strategy edit, the next skill-loading work must include `lumibot-api-reference` before code-writing tools or `start_backtest`. Load one specific `lumibot-api-reference` resource needed for the next implementation decision, then return to file work. For asset-class, pattern, or scaffold work, load this skill's one directly relevant `references/assets/*.md`, `references/patterns/*.md`, or `references/scaffolds.md` file. Add another focused skill or resource only for a separate requirement the first reference did not cover.

Never combine resource categories or path fragments. Copy one complete path
exactly as advertised by this skill. The general scaffold file is
`references/scaffolds.md`, never `references/patterns/scaffolds.md`. Pattern
resources are the separately advertised files under `references/patterns/`.

When the user has already supplied a fully specified historical rule whose
implementation must not vary with present market conditions, skip
current-market web search. In the visible first-build plan, mark the existing
research item `skipped` with that exact rationale and advance the workspace
item. Do not probe the research fixture and do not add a fallback plan item.

Authoring expectations:

- The saved revision must be real customer-specific strategy code, not a cleaned prompt, shell, infographic, or placeholder.
- Keep the code complete and runnable with imports, class definition, parameters, lifecycle hooks, trading logic, and the standard main harness.
- Use documented LumiBot methods and entities from this skill bundle. Do not invent helper methods because they sound plausible.
- For chartable strategies, add visible chart instrumentation using `add_line`, `add_marker`, and `add_ohlc` when OHLC bars are available.
- Implement the customer's rules exactly. Choose the first backtest window to fit the rules (see First test window in `backtest-rescue`); never reshape the rules so a short window trades, and never add fake fills, dummy orders, or backtest-only branches that bypass the user's real idea.
- If the first edit is incomplete, read the saved file again and edit again. Do not try to one-shot everything when a plan audit shows missing strategy fidelity, missing chart artifacts, or missing first-smoke tradeability.
- Every file edit creates a normal immutable revision. Use the newest revision returned by the file tool for the next file read or backtest.
- Strategy, AI strategy, revision, backtest, and plan item identifiers are
  opaque values. Copy them exactly from one successful tool result into the
  next call. Never retype, shorten, reconstruct, or alter even one character.
  Copy the literal identifier with no added punctuation, commas, labels, or whitespace.
  For file tools on the current attached workspace, omit both `strategyId` and `revisionId`
  when the tool supports conversation-scoped defaults. The server resolves the
  owned current revision; do not transcribe redundant UUIDs. Use the returned
  `editHandle` for edits that accept it, and verify the readback's returned
  revision matches the successful write. Explicit selectors are needed for a
  different strategy or a specific historical revision: copy the complete
  returned strategy/revision pair exactly. An edit advances the revision, not
  the strategy identity. Never reconstruct identifiers or combine their parts.
  For a newly created workspace, confirm `create_strategy` returned a
  `conversationUpdate` attaching that exact workspace before using defaults.
  If `conversationUpdate` is absent, use the exact returned new-workspace IDs
  even when an older workspace is still attached; never edit that older target.
  After a successful `get_file` readback proves the edited file and revision,
  do not add a redundant `list_files` call merely to reconfirm the same file.
- Every `replace_file` call must supply `path`, `editHandle`, and complete `content`
  as top-level arguments. Copy the exact path and latest handle from `get_file`;
  sending only content is an invalid call and saves no revision. For example,
  `{"path":"main.py","editHandle":"<exact returned handle>","content":"<complete saved source>"}`.
  Replace the example placeholders with the actual read handle and source.
  `patch_file` similarly requires the exact path, latest handle and operations.
- Copy the `skill_name` and `file_path` pair from the same loaded skill when
  calling `load_skill_resource`. A path advertised by one skill is not a resource
  of another skill; never reuse a previous path with a different skill name.

Plan expectations:

`update_plan_item` takes `target` and `patch`. Put `revisionId`, `status`,
`evidence`, and `outcome` inside `patch`, never beside it. For example:
`{"target":{"type":"position","position":3},"patch":{"status":"completed","revisionId":"<returned revision UUID>"}}`.
Copy the actual returned revision UUID; do not send the example placeholder.

For plan progress, use one ordered `update_plan_items` call to finish the current
row and start the next existing row. Use `update_plan_item` when only one row
changes. Target the exact one-based positions returned by `create_plan` or the
latest successful plan result; skipped rows retain their positions. Use an exact
returned item id only when the result omitted the position. Copy the returned
position rather than retyping an opaque UUID. Wait for the result
before another mutation. Never infer a target from completed domain actions.
Only one item may be active: new items default to pending while another item is
in progress. A child item does not create a second active-work lane.
A rejected plan mutation is not completed work. Read the returned current state,
correct the intended transition or arguments, and retry the required mutation
once before continuing. If it still fails, report the exact unresolved error;
do not silently continue as if the plan change succeeded.

Treat strategy, revision, backtest, AI-strategy, plan, order, and deployment
identifiers as copy-only values. Copy each complete value from one successful
tool result into the next call; never reconstruct it from memory or another
identifier. Do not issue multiple identifier-bearing file or revision calls in
the same assistant action. Make one call, verify its result, then make the next
call so every repeated identifier can be copied literally.

- A plan is a real agent work plan for complex tasks, not a UI decoration.
- Every plan item you create or add must include the exact field `completionCriteria`. This is a concise model-visible sentence that says what evidence makes that item done, such as a source link, revision id, backtest id, validated code condition, or user decision. Do not call `create_plan` or `add_plan_item` with label-only items. `add_plan_item` takes a nested `item` object, not legacy flat fields.
- When the visible plan ends at the current review item and the user asks to begin a new next step, first complete the current item and append that next step with `add_plan_item`, or reconcile both changes atomically with `replace_plan_items`. Do not target a nonexistent future position with an update tool, and do not execute the new domain action before the new plan item exists. After the item is present and in progress, execute its domain tool; a successful domain action does not substitute for the required visible plan transition.
- Update plan items explicitly with plan tools as work starts, completes, blocks, or changes. Do the update immediately after each major tool result instead of batching old progress at the end of the turn.
- Keep ordinary plan transitions sequential between domain actions. Use
  one ordered `update_plan_items` call to complete the current row with its
  outcome and start the next existing row. The final state must leave all earlier
  rows terminal and at most one row in_progress. Update each item only once in
  a batch, and wait for the result before another mutation. Never start a later
  row while leaving an earlier row unresolved. Use `replace_plan_items` only
  when the full visible list actually needs reconciliation.
- For a new first-build, group workspace creation, saved implementation and
  readback into one implementation item, followed by a launch item and a pending
  validation item. Include a research item when required. Each item's criteria
  must name its required evidence; file reads and metadata checks are actions
  inside these phases, not separate plan rows. Preserve an already-existing plan.
- Keep technical readback corrections inside the current implementation item.
  Repair the defect and verify the newest saved revision before completing that
  item; do not mark it partial just to append a new side repair row. A terminal
  failed backtest still needs its explicitly linked rescue follow-up.
- Do not rewrite an already-bound wait after a nonterminal status. The canonical
  helper already completed the launch row and set validation waiting. Leave that
  state unchanged and yield for the external event; do not send a second generic
  waiting update, mark validation in_progress, or add another wait row.
- Record partial research, unavailable sources, and limitations on the existing
  research item; do not append a completed documentation, evidence, or limitation row
  behind an unresolved earlier item merely to preserve that note.
- Do not call `add_plan_item` for a research fallback, research limitation,
  unavailable search source, partial search result, documentation note, or
  evidence note when the plan already contains a research item. Put that
  outcome on the existing research item, then advance the next existing item.
  A child row is still an added row and is invalid for this purpose.
- Do not add a plan row merely to record a research limitation or conservative fallback. Those are evidence on the existing research row; continue with the
  already-planned implementation row.
- If research returns no sources or a fixture-unavailable result, resolve the
  existing research row and advance the already-planned next row by position.
  Do not append a fallback child or side row such as "proceed despite
  unavailable research", even with a valid `parentItemId`; it duplicates the
  ordered plan and can violate current-item progression.
- For `replace_plan_items`, preserve existing items by their exact `itemId` and
  send only writable fields; always omit server-owned fields such as `position`, `createdAt`, and `updatedAt`.
  List order defines the replacement positions.
- If you create a plan and then discover that user input is truly required, update the current plan item to `waiting` with `waitReason=waiting_for_user` before asking the user. Include the exact missing decision in rationale/evidence, and do not leave the plan at 0/N or all pending while waiting for user input. If the blocker is a user no-auto-backtest preference, this waiting/blocker update happens only after the strategy code has been saved and read back; leave the plan in that waiting/blocked state and do not call `complete_plan`.
- Do not rely on file, strategy, skill, or backtest tools to advance plan state automatically.
- If an item is not complete, leave it pending or in progress. If the work changes, add, remove, skip, or block items honestly.
- When your own readback or audit finds a fixable defect in the code you just wrote,
  keep the existing implementation or audit item `in_progress`, correct the file,
  and read it back again under that same item. Do not mark an internally detected
  first-pass defect as `partial`, and do not append a correction item when the
  original implementation item already owns that work. A follow-up row is for a
  genuinely separate attempt after the original item is resolved, not an internal
  edit-and-readback loop.
- If a plan truly has multiple completed `partial` or `unsuccessful` attempts and
  requires a separate follow-up, use one `replace_plan_items` call with every
  unresolved attempt id in `dependsOnItemIds`. Preserve the existing ordered rows
  and resolve the progression boundary in that same replacement. Do not probe
  `add_plan_item` with one parent id at a time.
- A first-build plan should not be completed until the first smoke result has reached a terminal validated outcome, or the task is clearly blocked/cancelled for a reason other than a user choosing to delay paid validation. A no-auto-backtest preference is a waiting validation state, not a completed plan.

