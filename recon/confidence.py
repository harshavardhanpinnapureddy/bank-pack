"""How far can a weak clue be trusted? Measured on the dataset itself, on every run.

Payments settled by a quoted invoice, a PO or an email act as an answer key. We hide that
evidence, look for the invoice with the weak clue alone, and count how often it is right.

That only covers real customer payments. Lines the weak clue cannot place at all suggest
that other money arrives too, and some of it will equal an open invoice by accident. The
accident rate is measured by looking again with the true invoice taken away.
"""

from dataclasses import dataclass

from .rules import PROVEN_RULES, exact_amount_options, is_unnamed, name_options

AMOUNT, NAME = "amount and date", "payer name, amount and date"


@dataclass(frozen=True)
class Clue:
    options: callable       # (line, state, open invoices) -> possible sets of invoice ids
    applies: callable       # (line, state) -> does this line show nothing stronger?


CLUES = {
    AMOUNT: Clue(exact_amount_options, is_unnamed),
    NAME: Clue(name_options, lambda line, state: bool(state.payers[line.id])
               and not state.quotes_invoice(line)),
}


def measure(matches, state):
    """Return {clue: chance that its only answer is right}."""
    proven = {m.bank_ids[0]: tuple(sorted(m.invoice_ids)) for m in matches
              if m.rule in PROVEN_RULES and len(m.bank_ids) == 1}
    # Lines the clue had to place on its own: those it settled, and those still open.
    placed = {b: None for m in matches if m.rule not in PROVEN_RULES for b in m.bank_ids}
    unproven = [state.bank[b] for b in (*placed, *state.lines)]
    return {name: _chance(clue, proven, unproven, placed, state) for name, clue in CLUES.items()}


def _chance(clue, proven, unproven, placed, state):
    hits = tries = accidents = 0
    for bank_id, truth in proven.items():
        line = state.bank[bank_id]
        found = clue.options(line, state, state.invoices)
        if len(found) == 1:
            tries += 1
            hits += truth in found
        others = {i: inv for i, inv in state.invoices.items() if i not in truth}
        accidents += len(clue.options(line, state, others)) == 1
    right, accident = _rate(hits, tries), _rate(accidents, len(proven))

    lines = [b for b in unproven if clue.applies(b, state)]
    strangers = sum(b.id not in placed and not clue.options(b, state, state.open) for b in lines)
    fitting = len(lines) - strangers
    false_fits = strangers * accident / (1 - accident)
    return right * max(0.0, 1 - false_fits / fitting) if fitting else 0.0


def _rate(count, total):
    """Rule of succession: a perfect record on few examples is not treated as certainty."""
    return (count + 1) / (total + 2)
