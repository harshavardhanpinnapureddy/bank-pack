"""Best guesses for payments the rules could not prove.

A guess is made only for a payment that shows some evidence (a quoted invoice, a known
payer, or an exact amount), using the invoices the rules left open. Its chance starts as one
over the number of answers that fit equally well; decide.py then decides what to do with it.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from .confidence import AMOUNT
from .money import explain_amount
from .rules import (Match, _options, exact_amount_options, has_unconfirmed_email, is_unnamed,
                    name_options)


ONLY_AMOUNT = "only the amount and date fit"


@dataclass(frozen=True)
class Guess:
    bank_ids: tuple
    invoice_ids: tuple
    chance: float
    reason: str
    match: Match = None     # set if a rule proposed this as a match
    clue: str = None        # the measured clue behind it, if any

    def scaled(self, trust):
        return replace(self, chance=self.chance * trust)


def guesses(state):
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
        reason = reasons[bank_ids]
        yield Guess(bank_ids, best[bank_ids], 1 / answers, reason,
                    clue=AMOUNT if reason == ONLY_AMOUNT else None)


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
        return name_options(line, state, state.open), "payer name and amount fit"
    if is_unnamed(line, state):
        found = exact_amount_options(line, state, state.open)
        if has_unconfirmed_email(line, state):
            return found, "the amount fits, but an email about this payment could not be confirmed"
        return found, ONLY_AMOUNT
    return {}, ""


def _quoted_options(line, payers, state):
    """The quoted invoices. Without a known payer, the amount must fit as well."""
    groups = state.quoted[line.id] or [state.quoted_po[line.id]]
    groups = [[i for i in g if i.id in state.open and i.issued <= line.date
               and (not payers or i.customer_id in payers)] for g in groups]
    options = _options(groups) if all(groups) else {}
    fits = {ids: v for ids, v in options.items() if explain_amount(line, v, state.fx)}
    return fits or (options if payers else {})

