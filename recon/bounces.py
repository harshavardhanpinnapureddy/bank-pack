"""Find credits that were later reversed. A reversed credit settles nothing.

Missing a bounce causes a wrong match, while over-flagging only loses a match. So a later
debit blocks a credit on either sign alone, whatever its wording:
- it quotes the credit's bank reference, even if the amount differs (a bank may add charges);
- it has the same amount. If it could belong to several credits, all of them are blocked,
  except those showing another reference than the debit, when a credit without one remains.
A credit that shows both signs is certain, and then the debit blocks nothing else.

A debit with neither sign may still be a reversal, if it says so or names a customer. It
then blocks the credit it most likely reverses: the closest smaller amount.
"""

from .references import same_reference
from .settings import REVERSAL_WORDS


def find_bounced(bank, references, names):
    """Return {credit id: reason} for credits that must not be matched."""
    credits = [(line, references.transaction_references_in(line.description))
               for line in bank.values() if line.amount > 0]
    shown = {credit.id: own for credit, own in credits}
    blocked, unlinked, delays = {}, [], []
    for debit in bank.values():
        if debit.amount >= 0:
            continue
        quoted = references.transaction_references_in(debit.description)
        signs = {}
        for credit, own in credits:
            if credit.date > debit.date:
                continue
            same_amount = round(credit.amount + debit.amount, 2) == 0
            same_ref = any(same_reference(a, b) for a in quoted for b in own)
            if same_amount or same_ref:
                signs[credit.id] = (same_amount, same_ref)
        certain = {c: s for c, s in signs.items() if all(s)}
        if quoted and not certain:
            uncontradicted = {c: s for c, s in signs.items() if s[1] or not shown[c]}
            signs = uncontradicted or signs
        delays += [(debit.date - bank[c].date).days for c in certain]
        for credit_id, (same_amount, same_ref) in (certain or signs).items():
            why = " and ".join(["same amount"] * same_amount + ["same reference"] * same_ref)
            blocked[credit_id] = f"reversed by {debit.id} ({why})"
        if not signs:
            unlinked.append(debit)

    earlier = [credit for credit, _ in credits if credit.id not in blocked]
    for debit in unlinked:
        for credit in _likely_origin(debit, earlier, names, max(delays, default=None)):
            blocked[credit.id] = f"probably reversed by {debit.id} (closest amount)"
    return blocked


def _likely_origin(debit, credits, names, longest_delay):
    """`longest_delay` is the slowest certain reversal in this data, or None if there is none."""
    payers = names.customers_in(debit.description)
    if not payers and not REVERSAL_WORDS.search(debit.description):
        return []
    pool = [c for c in credits if c.date <= debit.date and c.amount < -debit.amount
            and (longest_delay is None or (debit.date - c.date).days <= longest_delay)]
    if payers:
        pool = [c for c in pool if payers & names.customers_in(c.description)] or pool
    closest = max((c.amount for c in pool), default=None)
    return [c for c in pool if c.amount == closest]
