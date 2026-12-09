"""Carry changes made to the Baseline into scenarios that were cloned from it.

Scenarios are full copies, so they keep the data as it was when they were made.
When the Baseline is edited, ``baseline_changes`` lists what changed and
``apply_changes`` copies the chosen changes into a scenario. A change is only
applied where the scenario still has the Baseline's old value: anything the
scenario changed on purpose (its own retirement age, a different withdrawal)
is kept and reported as kept.

Everything here works on plan dicts (``serialize.plan_to_dict``).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

# Lists of items in a plan, and how an item is recognised in two versions.
LISTS = {
    "pots": "Account", "incomes": "Income", "expenses": "Spending", "contributions": "Contribution",
    "withdrawals": "Withdrawal", "events": "Life event", "one_off_charges": "One-off charge",
    "assets": "Property / asset", "annuities": "Annuity purchase", "past_gifts": "Past gift",
}
# Single values (dotted paths) worth carrying across. The plan name never is.
SECTIONS = ("client", "partner", "assumptions")
SKIP = {"name"}
SKIP_ASSUMPTIONS = {"atr_returns", "platforms", "tax_rules", "iht"}

LABELS = {
    "date_of_birth": "date of birth", "retirement_age": "retirement age", "state_pension_age": "State Pension age",
    "scottish_taxpayer": "Scottish taxpayer", "inflation": "inflation", "end_age": "plan to age",
    "amount": "amount", "value": "value", "start_age": "from age",
    "growth_rate": "growth", "frequency": "frequency", "return_scenario": "return scenario",
}
ITEM_LABELS = {**LABELS, "end_age": "to age"}


@dataclass
class Change:
    id: str
    label: str
    kind: str  # "add" | "remove" | "set"
    path: tuple  # ("pots", key) / ("pots", key, field) / ("client", field) / ("withdrawal_order",)
    old: object = None
    new: object = None

    @property
    def what(self) -> str:
        """The label without the values, e.g. "Client: retirement age"."""
        return self.label.split(" → ")[0].rsplit(" ", 1)[0] if " → " in self.label else self.label


@dataclass
class ApplyResult:
    plan: dict
    applied: list[str] = field(default_factory=list)  # labels
    kept: list[str] = field(default_factory=list)  # labels the scenario had changed itself


def _keys(items: list[dict], list_name: str) -> list[str]:
    """A stable key per item: pots by id, other items by name (numbered if repeated)."""
    seen: dict[str, int] = {}
    out = []
    for it in items:
        base = str(it.get("id")) if list_name in ("pots", "assets") and it.get("id") else str(it.get("name", ""))
        n = seen.get(base, 0)
        seen[base] = n + 1
        out.append(base if n == 0 else f"{base} #{n + 1}")
    return out


def _by_key(plan: dict, list_name: str) -> dict[str, dict]:
    items = plan.get(list_name) or []
    return dict(zip(_keys(items, list_name), items))


def _money(v) -> str:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"£{v:,.0f}" if abs(v) >= 1 else f"{v:g}"
    return "none" if v is None else str(v)


def _fmt(fieldname: str, v) -> str:
    if fieldname in ("inflation", "growth_rate", "tax_rate", "rate", "initial_fee") and isinstance(v, (int, float)):
        return f"{v * 100:g}%"
    if fieldname in ("amount", "value", "cost_basis"):
        return _money(v)
    if isinstance(v, bool):
        return "yes" if v else "no"
    return "none" if v is None else str(v)


def baseline_changes(old: dict, new: dict) -> list[Change]:
    """What changed between two versions of the Baseline, in plain words."""
    out: list[Change] = []
    for section in SECTIONS:
        a, b = old.get(section) or {}, new.get(section) or {}
        if section == "partner" and (not a) != (not b):
            out.append(Change(f"{section}", "Partner added" if b else "Partner removed", "set",
                              (section,), a or None, b or None))
            continue
        for k in sorted(set(a) | set(b)):
            if k in SKIP or (section == "assumptions" and k in SKIP_ASSUMPTIONS):
                continue
            if a.get(k) != b.get(k):
                who = {"client": "Client", "partner": "Partner", "assumptions": "Assumption"}[section]
                out.append(Change(f"{section}.{k}", f"{who}: {LABELS.get(k, k.replace('_', ' '))} "
                                  f"{_fmt(k, a.get(k))} → {_fmt(k, b.get(k))}", "set", (section, k), a.get(k), b.get(k)))
    for name, noun in LISTS.items():
        a, b = _by_key(old, name), _by_key(new, name)
        for key in b.keys() - a.keys():
            item = b[key]
            amount = item.get("value", item.get("amount"))
            out.append(Change(f"{name}+{key}", f"{noun} added: {item.get('name', key)}"
                              + (f" ({_money(amount)})" if amount is not None else ""), "add", (name, key), None, item))
        for key in a.keys() - b.keys():
            out.append(Change(f"{name}-{key}", f"{noun} removed: {a[key].get('name', key)}", "remove",
                              (name, key), a[key], None))
        for key in a.keys() & b.keys():
            for k in sorted(set(a[key]) | set(b[key])):
                if a[key].get(k) != b[key].get(k):
                    label = ITEM_LABELS.get(k, k.replace("_", " "))
                    out.append(Change(f"{name}.{key}.{k}", f"{noun} {b[key].get('name', key)}: {label} "
                                      f"{_fmt(k, a[key].get(k))} → {_fmt(k, b[key].get(k))}", "set",
                                      (name, key, k), a[key].get(k), b[key].get(k)))
    if old.get("withdrawal_order") != new.get("withdrawal_order"):
        out.append(Change("withdrawal_order", "Order accounts are drawn from", "set", ("withdrawal_order",),
                          old.get("withdrawal_order"), new.get("withdrawal_order")))
    order = {n: i for i, n in enumerate([*SECTIONS, *LISTS, "withdrawal_order"])}
    out.sort(key=lambda c: (order.get(c.path[0], 99), c.label))
    return out


def _current(plan: dict, c: Change):
    head = c.path[0]
    if head in SECTIONS:
        sect = plan.get(head) or None
        return sect if len(c.path) == 1 else (sect or {}).get(c.path[1])
    if head == "withdrawal_order":
        return plan.get("withdrawal_order")
    item = dict(zip(_keys(plan.get(head) or [], head), plan.get(head) or [])).get(c.path[1])
    return item.get(c.path[2]) if item is not None and len(c.path) > 2 else item


def apply_changes(scenario: dict, changes: list[Change], only: set[str] | None = None) -> ApplyResult:
    """Copy Baseline changes into a scenario, keeping anything the scenario changed itself."""
    plan = copy.deepcopy(scenario)
    res = ApplyResult(plan)
    for c in changes:
        if only is not None and c.id not in only:
            continue
        head = c.path[0]
        if _current(plan, c) == c.new and c.kind == "set":
            continue  # already has it (e.g. a new account was added to the order above)
        if head in SECTIONS:
            if len(c.path) == 1:  # partner added or removed
                if (plan.get(head) or None) == c.old:
                    plan[head] = copy.deepcopy(c.new)
                    res.applied.append(c.label)
                else:
                    res.kept.append(c.what)
                continue
            sect = plan.setdefault(head, {}) or {}
            plan[head] = sect
            if sect.get(c.path[1]) == c.old:
                sect[c.path[1]] = copy.deepcopy(c.new)
                res.applied.append(c.label)
            else:
                res.kept.append(c.what)
        elif head == "withdrawal_order":
            if plan.get("withdrawal_order") == c.old:
                plan["withdrawal_order"] = list(c.new or [])
                res.applied.append(c.label)
            else:
                res.kept.append(c.what)
        else:
            items = plan.setdefault(head, [])
            keyed = dict(zip(_keys(items, head), items))
            key = c.path[1]
            if c.kind == "add":
                if key in keyed:
                    res.kept.append(c.what)
                else:
                    items.append(copy.deepcopy(c.new))
                    if head == "pots" and c.new.get("id") and c.new["id"] not in plan.get("withdrawal_order", []):
                        plan.setdefault("withdrawal_order", []).append(c.new["id"])
                    res.applied.append(c.label)
            elif c.kind == "remove":
                if keyed.get(key) == c.old:
                    items.remove(keyed[key])
                    if head == "pots":
                        plan["withdrawal_order"] = [p for p in plan.get("withdrawal_order", []) if p != key]
                    res.applied.append(c.label)
                else:
                    res.kept.append(c.what)
            else:
                item = keyed.get(key)
                if item is not None and item.get(c.path[2]) == c.old:
                    item[c.path[2]] = copy.deepcopy(c.new)
                    res.applied.append(c.label)
                else:
                    res.kept.append(c.what)
    return res
