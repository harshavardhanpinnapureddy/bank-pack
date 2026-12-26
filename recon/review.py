"""Best guesses for payments the rules could not prove, sent to a person when it pays.

A guess never becomes a match. It is made only for a payment that shows some evidence (a
quoted invoice, a known payer, or an exact amount), using the invoices the rules left open.
Its chance of being right is one over the number of answers that fit equally well, and the
price sheet then decides whether that chance is worth a review.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import combinations

from .money import explain_amount
from .names import is_anonymous
from .rules import _in_usual_window, _name_options, _options
from .settings import MAX_BATCH


@dataclass(frozen=True)
class Guess:
    bank_ids: tuple
    invoice_ids: tuple
    chance: float
    reason: str


def suggest_reviews(state, prices):
    """Guesses with a positive expected value, using each line and invoice at most once."""
    used, chosen = set(), []
    for guess in sorted(_guesses(state), key=lambda g: -g.chance):    # ties: earliest payment
        value = prices["review"] + guess.chance * prices["review_was_right_bonus"]
        ids = {*guess.bank_ids, *guess.invoice_ids}
        if value > 0 and not ids & used:
            chosen.append(guess)
            used |= ids
    return chosen


def _guesses(state):
    options = defaultdict(set)      # bank ids -> possible sets of invoice ids
    reasons = {}
    for match in state.contested:
        options[match.bank_ids].add(tuple(sorted(match.invoice_ids)))
        reasons[match.bank_ids] = "several payments claim the same invoice"
    for line in state.lines.values():
        found, reason = _possible_answers(line, state)
        if found:
            options[(line.id,)], reasons[(line.id,)] = set(found), reason

    best = {bank_ids: min(found, key=lambda ids: (_days_from_due(bank_ids, ids, state), ids))
            for bank_ids, found in options.items()}
    rivals = Counter(i for ids in best.values() for i in ids)
    order = sorted(best, key=lambda ids: max(state.bank[b].date for b in ids))
    for bank_ids in order:
        answers = len(options[bank_ids]) * max(rivals[i] for i in best[bank_ids])
        yield Guess(bank_ids, best[bank_ids], 1 / answers, reasons[bank_ids])


def _days_from_due(bank_ids, invoice_ids, state):
    paid = max(state.bank[b].date for b in bank_ids)
    return sum(abs((paid - state.invoices[i].due).days) for i in invoice_ids)


def _possible_answers(line, state):
    """(sets of invoice ids, reason), from the strongest evidence the line shows."""
    payers = state.payers[line.id]
    if state.quotes_invoice(line):
        found = _quoted_options(line, payers, state)
        if found:
            return found, "quotes the invoice, but something does not agree"
    if payers:
        return _name_options(line, state), "payer name and amount fit"
    if is_anonymous(line.description):
        return _exact_amount_options(line, state), "only the amount and date fit"
    return {}, ""


def _quoted_options(line, payers, state):
    """The quoted invoices. Without a known payer, the amount must fit as well."""
    groups = state.quoted[line.id] or [state.quoted_po[line.id]]
    groups = [[i for i in g if i.id in state.open and i.issued <= line.date
               and (not payers or i.customer_id in payers)] for g in groups]
    options = _options(groups) if all(groups) else {}
    fits = {ids: v for ids, v in options.items() if explain_amount(line, v, state.fx)}
    return fits or (options if payers else {})


def _exact_amount_options(line, state):
    """Nothing but the amount links these, so fees and exchange rates get no allowance."""
    pools = [[i for i in invoices if i.id in state.open and i.currency == "INR"
              and _in_usual_window(line, i)] for invoices in state.by_customer.values()]
    for sizes in ((1,), range(2, MAX_BATCH + 1)):
        found = {tuple(sorted(i.id for i in invoices))
                 for pool in pools for size in sizes for invoices in combinations(pool, size)
                 if round(sum(i.amount for i in invoices) - line.amount, 2) == 0}
        if found:
            return found
    return set()
