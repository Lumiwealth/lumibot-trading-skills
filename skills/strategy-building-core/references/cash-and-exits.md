## Cash-bounded stock entry and complete exits

For new Python cash-only entries or an authorized execution repair, use the complete supported pattern below. Preserve an explicitly requested order policy and unrelated behavior in a narrow edit; do not convert an existing strategy merely to copy an example. Disclose the chosen execution-price and fee assumptions.

- A submitted sell is not available proceeds. Reconcile confirmed fills, remaining positions and refreshed cash before spending its proceeds; an iteration boundary alone does not confirm settlement.

- Before marking allocation/sizing Rules verified, inspect the executed run's minimum cash, fees, order lifecycle and remaining positions with the available artifact tools. Successful completion, positive returns or a code-only Rules review cannot establish cash correctness. Negative cash without authorized borrowing is a mismatch to investigate and repair on the saved revision; do not call that Rule PASS or silently add a deposit.

For an unleveraged stock/ETF strategy, a prior signal close is not the next
market fill price. Even a fee allowance or small cash buffer cannot guarantee
that a market order fits cash after a gap. Use an execution price bound when
appropriate, or a documented broker-native cash amount order if supported.
Do not silently change an explicitly requested market-order policy. Disclose a
chosen limit-entry policy and its unfilled-order risk; never use a future close.

This complete example submits a whole-share DAY limit order within a verified
cash budget and configured fee upper bound. Supply a valid exchange price/tick,
fee rate and total fixed-fee bound for the entry. Do not invent zero fees.
`spendable_cash` already reflects the requested allocation and unresolved buy
commitments not yet deducted by the broker; do not double-reserve an amount the
broker has already deducted. Unconfirmed sell proceeds are not spendable cash.
Reconcile existing orders for this asset before calling it. The example does
not own signal conditions, allocation decisions or the order lifecycle.

```python
from decimal import Decimal, InvalidOperation, ROUND_FLOOR


def submit_cash_bounded_entry(strategy, asset, *, spendable_cash, limit_price,
                              percent_fee, fixed_fee_bound):
    try:
        balance, budget, price, fee_rate, fixed_fee = (
            Decimal(str(value)) for value in (
                strategy.get_cash(), spendable_cash, limit_price,
                percent_fee, fixed_fee_bound,
            )
        )
        if (not all(value.is_finite() for value in (balance, budget, price, fee_rate, fixed_fee))
                or price <= 0 or fee_rate < 0 or fixed_fee < 0):
            raise ValueError("Invalid cash, price or fee evidence")
    except (InvalidOperation, TypeError, ValueError):
        strategy.log_message("Entry not submitted: cash, price or fee evidence is unavailable or invalid.")
        return None
    available = min(balance, budget)
    quantity = int(((available - fixed_fee) / (price * (1 + fee_rate))).to_integral_value(rounding=ROUND_FLOOR))
    if quantity <= 0:
        return None
    order = strategy.create_order(asset, quantity, "buy", limit_price=float(price), time_in_force="day")
    return strategy.submit_order(order)


def submit_full_exit(strategy, asset, *, unresolved_orders):
    if unresolved_orders:
        return None
    return strategy.close_position(asset)
```

Keep unfilled and partially filled order IDs until their state and remaining
position are reconciled. A cancel request, `is_active() == False`, or a submitted
exit does not establish completion. Preserve accepted exit intent across a
rejection, partial fill or restart; reconcile the actual remaining quantity
before another submission. Scope this to the affected risk unit, not unrelated
symbols. For deadlines and callbacks, use `lumibot-api-reference` resource
`references/fast-order-management.md`. For a duplicate-order repair, load this
skill's `references/order-operation-ownership.md` before editing. Trace every
callback, polling, fallback and queue continuation path, and repair their shared
preparation/publication/completion owner. Preserve valid remaining legs and the
next independent entry; a callback-only guard or a lock only in submit_order
leaves queued duplicate work alive. Read back the complete causal repair.

For partial/canceled hedge replacements or late/repeated executions, load this
skill's `references/order-quantity-accounting.md` and
`references/order-quantity-example.py` before editing. Track the original
entry's obligation across ALL attempts, including retired orders; an account
position is not proof of this entry's executed quantity. Newly reported old
fills can require canceling and resizing a live replacement. Preserve the next
independent entry and every unrelated trading policy.

After several writes, use the LAST successful mutation/readback as the saved
revision. Report the saved behavior and use the product's structured revision
card for its identity. Omit manually transcribed revision UUIDs and display
versions from the final prose; an earlier base or intermediate revision is not
the saved result. Copy exact returned IDs only where a tool requires them.
If a text patch fails because its old fragment is missing, inspect the current
saved method. The desired behavior may already exist from an earlier write.
Keep that verified revision if so; otherwise repair the missing requirement
using current unique context. Do not claim a failed patch itself was saved.

The full-exit helper deliberately delegates quantity and closing side to the
supported API; never replace a fractional position with `int(position.quantity)`.

Before claiming an unleveraged backtest is correct, inspect its actual minimum
cash, submitted orders, fills and remaining positions. When reporting a sizing
or allocation change, distinguish the requested target or cap from actual filled
exposure and residual cash. Disclose material differences from rounding, fees,
unfilled orders or execution prices; a configured percentage is not a measured
holding. Keep the explanation concise and grounded in the executed run.
Positive ending cash and
a completed engine status do not excuse an earlier overdraft or abandoned exit.
Repair and retest the same requested rules; never mask debt with `adjust_cash`,
fake deposits or a changed signal. Inspect the returned artifact inventory and
schema before claiming a required historical input is missing. These Python
examples are for fixed-rule strategies, not controllers around AI-owned trading.

The conversation already has a data-provider default. Do not call
`set_data_provider` merely to select or reselect `botspot_auto`. Call it only
when the user explicitly requests a different provider or a tool result proves
that the configured provider must change. Provider selection is not a
first-build prerequisite.

After `start_backtest` returns a real `externalWaitId`, call
`record_external_wait_in_plan` before any `update_plan_item`,
`replace_plan_items`, status poll, retry, or assistant text. Do not try to mark
an item waiting directly. Pass the returned `externalWaitId` with the plan
targets; omit optional external/revision identity assertions. The helper
resolves and validates the exact backtest and revision from the owned stored wait.
When the plan has separate launch and result-review rows, pass BOTH selectors:
`currentItemTarget` is the unfinished launch row, `waitingItemTarget` is the
later result-review row. The helper completes launch and waits on review in one
mutation. For one combined launch/review row, use that same row for both targets.
Copy selector objects from the latest active plan; do not leave an earlier launch
row pending while trying to attach the wait only to a later review row.

Use this as the main direct-edit strategy-building skill for new BotSpot strategies and substantial strategy rewrites.

