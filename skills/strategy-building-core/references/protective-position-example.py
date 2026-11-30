"""Standing stop and accepted-exit reconciliation for one owned long position.

For a long strategy without a requested protective stop, this same owner can
retain full-exit intent with stop_for=lambda position: None. Do not invent a
stop. Reconcile before reading new signals or taking entry-only early returns;
checking pending orders only after a held-position branch leaves duplicate exits
possible. The signal and entry hooks below remain the customer's own policy.

Minimal full-exit-only wiring:
  class PositionLoop:
      def on_trading_iteration(self):
          self.position_owner.reconcile()
          if self.exit_signal():
              self.position_owner.request_exit()
              return
          if self.position_owner.exit_requested:
              return
          self.consider_entry()
End full-exit-only wiring.

Create position_owner once in initialize with this complete component and
caller-owned state. Preserve the documented fill/cancel callback reconciliation
below. An existing equivalent owner needs no replacement. This is one supported
long-position policy, not a ban on simultaneous orders or another valid policy.

Adapt this component into the strategy, preserving its signals and sizing. The
caller owns the stop rule: stop_for(position) may use aggregate fill basis or a
signal's price level. Construct once with a dictionary kept in self.vars. Call
reconcile at EVERY iteration and from partial/full-fill and canceled callbacks;
call request_exit when a signal accepts a full exit. That intent survives a
later signal reversal, rejection, partial fill and restart. A terminal-order
callback and regular reconciliation are both needed. Entry decisions remain
outside this component. It never turns a missing position read into flatness.

Complete callback integration (the executable mixin is below):
  class ProtectedLongStrategy(PositionProtectionCallbacks, Strategy):
      def initialize(self):
          self.asset = Asset(**self.parameters['asset'])
          self.initialize_position_protection(self.asset,
              lambda position: float(position.avg_fill_price) * (1 - self.parameters['stop_pct']))
      def on_trading_iteration(self):
          self.position_owner.reconcile()
          if self.exit_signal():
              self.position_owner.request_exit()
              return
          if not self.position_owner.exit_requested:
              self.consider_entry()
End complete callback integration.

Strategy/Asset imports and the customer's signal/entry methods belong to the
strategy. Merge these callback bodies into existing callbacks rather than
overwriting their other work. Fill callbacks place protection before they
return; iteration reconciliation heals missed events, not the first fill.
Keep the submit_order integration too: it reserves the owned logical entry
before a continuous future resolves to a dated contract. Protection and exits
then retain that exact position asset until its confirmed close, including
after a scheduled restart; never infer ownership by a symbol or root prefix.
The callback mixin can also call a custom position_owner exposing asset and
reconcile(). Keep that owner for partial targets or multiple tranches: the
LongPositionProtection policy below is one stop and a full accepted exit, not
a replacement for the customer's scale-out policy.
Custom owners may expose observe_submission(order) and
accepts_order_event(order, position) to bind owned callbacks to the exact dated
contract. An unchanged continuous asset is not a callback ownership test.
A daily entry signal does not change this standing broker order into a daily
price check. Broker stop/gap behavior still follows the selected venue.
"""
from collections.abc import Callable
import math
from threading import RLock
from typing import Any


class PositionProtectionCallbacks:
    """Native callback wiring shared by the chosen position-order owner.

    Put this mixin before Strategy in the inheritance list, or merge its submit
    and callback bodies into existing handlers. Custom owners need only expose
    asset and reconcile(); they need not use LongPositionProtection's policy.
    """
    vars: "Any"

    def initialize_position_protection(self, asset: Any,
                                       stop_for: Callable[[Any], float | None]) -> None:
        state = self.vars.get('position_protection_state', {})
        self.vars.set('position_protection_state', state)
        self.position_owner = LongPositionProtection(self, asset, state, stop_for)

    def submit_order(self, order: Any, *args: Any, **kwargs: Any) -> Any:
        owner = getattr(self, 'position_owner', None)
        observe = getattr(owner, 'observe_submission', None)
        if callable(observe):
            for item in order if isinstance(order, list) else [order]:
                observe(item)  # reserve before the broker can bind a dated contract
        # The next MRO member is Strategy (or a compatible submitter), not object.
        return super().submit_order(order, *args, **kwargs)  # type: ignore[misc]

    def _reconcile_position_protection(self, order: Any, position: Any = None) -> None:
        accepts = getattr(self.position_owner, 'accepts_order_event', None)
        matches = (accepts(order, position) if callable(accepts)
                   else order.asset == self.position_owner.asset)
        if matches:
            self.position_owner.reconcile()

    def on_partially_filled_order(self, position: Any, order: Any, price: float,
                                 quantity: float, multiplier: float) -> None:
        self._reconcile_position_protection(order, position)

    def on_filled_order(self, position: Any, order: Any, price: float,
                        quantity: float, multiplier: float) -> None:
        self._reconcile_position_protection(order, position)

    def on_canceled_order(self, order: Any) -> None:
        self._reconcile_position_protection(order)


class LongPositionProtection:
    def __init__(self, strategy: Any, asset: Any, state: dict[str, Any],
                 stop_for: Callable[[Any], float | None]) -> None:
        self.strategy, self.requested_asset, self.state, self.stop_for = strategy, asset, state, stop_for
        stored_asset = state.get('position_asset')
        self.asset = type(asset).from_dict(stored_asset) if stored_asset else asset
        self._lock = RLock()
        self._publishing = False
        self._reconciling = False
        self._needs_reconcile = False
        self._observation_generation = 0
        self._orders_by_id: dict[str, Any] = {}
        self.state.setdefault('exit_requested', False)
        self.state.setdefault('order_ids', [])
        self.state.setdefault('uncertain_ids', [])
        self.state.setdefault('position_closed', False)

    def observe_submission(self, order: Any) -> None:
        if order.asset == self.requested_asset or order.asset == self.asset:
            with self._lock:
                self._remember(order)

    def accepts_order_event(self, order: Any, position: Any = None) -> bool:
        identity = str(order.identifier)
        with self._lock:
            reservations = [(key, self._orders_by_id.get(key))
                            for key in self.state['order_ids']]
        previous = next((key for key, owned in reservations
                         if key == identity or owned is order
                         or (owned is not None and str(owned.identifier) == identity)), None)
        if previous is None:
            return False
        tracked = self.strategy.get_order(identity)
        if tracked is None or tracked.asset != order.asset:
            return False
        if getattr(tracked, 'strategy', None) != self.strategy.name:
            return False
        with self._lock:
            self._remember(tracked, previous)
            if order.asset != self.asset:
                # Only the exact reserved logical entry may establish its real
                # dated position. Another expiry/root is never inferred by name.
                if (self.asset != self.requested_asset
                        or getattr(self.requested_asset, 'asset_type', None) != 'cont_future'
                        or position is None or position.asset != order.asset
                        or float(position.quantity) <= 0):
                    return False
                self.asset = position.asset
                self.state['position_asset'] = self.asset.to_dict()
                self.state['position_closed'] = False
            elif position is not None and position.asset == self.asset:
                self.state['position_closed'] = float(position.quantity) == 0
        return True

    def _release_closed_asset(self) -> None:
        with self._lock:
            if self.state['position_closed']:
                self.asset = self.requested_asset
                self.state.pop('position_asset', None)
                self.state['position_closed'] = False

    @property
    def exit_requested(self) -> bool:
        return bool(self.state['exit_requested'])

    def request_exit(self) -> None:
        with self._lock:
            self.state['exit_requested'] = True
        self.reconcile()

    def _remember(self, order: Any, previous: str | None = None) -> str:
        identity = str(order.identifier)
        if previous is not None and previous != identity:
            self._orders_by_id.pop(previous, None)
            for field in ('order_ids', 'uncertain_ids'):
                self.state[field] = list(dict.fromkeys(
                    identity if key == previous else key for key in self.state[field]))
        self._orders_by_id[identity] = order
        if identity not in self.state['order_ids']:
            self.state['order_ids'].append(identity)
        return identity

    def _orders(self) -> list[Any] | None:
        for order in self.strategy.get_orders():
            if order.asset == self.asset and not order.parent_identifier:
                self._remember(order)
        active = []
        seen = set()
        for identity in list(self.state['order_ids']):
            local = self._orders_by_id.get(identity)
            if local is not None:
                identity = self._remember(local, identity)
            if identity in seen:
                continue
            seen.add(identity)
            current = self.strategy.get_order(identity)
            if current is not None:
                identity = self._remember(current, identity)
            order = self._orders_by_id.get(identity)
            if order is None:
                return None  # A missing read cannot retire a saved reservation.
            if identity in self.state['uncertain_ids']:
                if order.status == 'error':
                    return None  # Dispatch failure is not broker rejection.
                if not order.is_active():
                    self.state['uncertain_ids'].remove(identity)
            if order.is_active():
                active.append(order)
            else:
                self.state['order_ids'].remove(identity)
        return active

    def _publish(self, order: Any) -> None:
        original = self._remember(order)  # reserve before callback-capable IO
        self.state['uncertain_ids'].append(original)
        self._publishing = True
        try:
            returned = self.strategy.submit_order(order)
            current = self._remember(order, original)
            if returned is not None:
                stale_id = str(returned.identifier) == original and current != original
                stale_state = ((bool(order.transactions) and not returned.transactions)
                               or (not order.is_active() and returned.is_active()))
                if not stale_id and not stale_state:
                    current = self._remember(returned, current)
                if current in self.state['uncertain_ids']:
                    self.state['uncertain_ids'].remove(current)
        finally:
            if original in self.state['order_ids']:
                self._remember(order, original)
            self._publishing = False

    def _cancel(self, orders: list[Any]) -> None:
        self._publishing = True
        try:
            for order in orders:
                try:
                    self.strategy.cancel_order(order)
                except Exception:
                    self.strategy.log_message('Cancellation unconfirmed; retain order and exit intent.')
        finally:
            self._publishing = False
        if orders and all(not order.is_active() for order in orders):
            self.reconcile()

    def reconcile(self) -> None:
        # One controller owns broker work. Callbacks queue a fresh observation
        # without waiting for its network result or holding a state-only lock.
        with self._lock:
            self._observation_generation += 1
            self._needs_reconcile = True
            if self._reconciling:
                return
            self._reconciling = True
        try:
            while True:
                with self._lock:
                    self._needs_reconcile = False
                    generation = self._observation_generation
                self._reconcile_once(generation)
                with self._lock:
                    if self._needs_reconcile:
                        continue
                    self._reconciling = False
                    return
        except BaseException:
            with self._lock:
                self._reconciling = False
            raise

    def _reconcile_once(self, generation: int) -> None:
        position = self.strategy.get_position(self.asset)
        held = float(position.quantity) if position is not None else 0.0
        if not math.isfinite(held):
            return
        active = self._orders()
        if active is None:
            return
        stops = [o for o in active if o.side == 'sell' and o.stop_price is not None]
        if self.exit_requested:
            conflicts = [o for o in active if o.side == 'buy' or o.stop_price is not None]
            if conflicts:
                self._cancel(conflicts)
                return  # cancellation REQUEST is not terminal confirmation
            if active:
                return  # keep an accepted unfinished market exit
            if held > 0:
                self._publish(self.strategy.create_order(self.asset, held, 'sell'))
            else:
                with self._lock:
                    if generation == self._observation_generation:
                        self.state['exit_requested'] = False
                        self._release_closed_asset()
            return
        if held <= 0:
            self._cancel(stops)
            if not active:
                self._release_closed_asset()
            return
        stop = self.stop_for(position)
        if stop is None or not math.isfinite(float(stop)) or stop <= 0:
            return  # caller must expose unavailable basis/price, never invent one
        remaining = sum(float(o.quantity) - sum(float(t.quantity) for t in o.transactions)
                        for o in stops)
        if len(stops) == 1 and math.isclose(remaining, held) and math.isclose(float(stops[0].stop_price), stop):
            return
        if stops:
            self._cancel(stops)
            return
        self._publish(self.strategy.create_order(self.asset, held, 'sell',
                      stop_price=stop, time_in_force='gtc'))
