"""Run the rules from strongest to weakest evidence and keep only uncontested matches."""

from collections import Counter

from .bounces import find_bounced
from .emails import read_advices
from .names import NameIndex
from .references import ReferenceIndex
from .rules import RULES, Held, Match, State


def reconcile(data):
    """Return (matches, held). Lines no rule applies to appear in neither."""
    return run_rules(data)[:2]


def run_rules(data):
    """Return (matches, held, state); the state holds what the rules left unsettled."""
    names, references = NameIndex(data.customers), ReferenceIndex(data.invoices)
    bounced = find_bounced(data.bank, references, names)
    lines = [b for b in data.bank.values() if b.amount > 0 and b.id not in bounced]
    state = State(data, lines, names, references,
                  read_advices(data.emails, names, references))
    matches = []
    held = {bank_id: Held(bank_id, "bounce", reason) for bank_id, reason in bounced.items()}
    for rule in RULES:
        outcomes = list(rule(state))
        held.update((o.bank_id, o) for o in outcomes if isinstance(o, Held))
        accepted, contested = _uncontested([o for o in outcomes if isinstance(o, Match)])
        for match in accepted:
            matches.append(match)
            for bank_id in match.bank_ids:
                held.pop(bank_id, None)
        state.contested.extend(contested)
        for match in contested:
            for bank_id in match.bank_ids:
                held[bank_id] = Held(bank_id, match.rule, "conflicts with another payment")
        # Contested lines and invoices are also closed, so a weaker rule cannot pick a side.
        for match in (*accepted, *contested):
            for bank_id in match.bank_ids:
                state.lines.pop(bank_id, None)
            for invoice_id in match.invoice_ids:
                state.open.pop(invoice_id, None)
    return matches, list(held.values()), state


def _uncontested(proposals):
    """Separate proposals that share a bank line or an invoice with a different proposal."""
    unique = {(m.bank_ids, m.invoice_ids): m for m in proposals}.values()
    claims = Counter(x for m in unique for x in (*m.bank_ids, *m.invoice_ids))
    accepted, contested = [], []
    for m in unique:
        clash = any(claims[x] > 1 for x in (*m.bank_ids, *m.invoice_ids))
        (contested if clash else accepted).append(m)
    return accepted, contested
