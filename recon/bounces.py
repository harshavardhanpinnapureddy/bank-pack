"""Find credits that were later reversed. A reversed credit settles nothing.

Missing a bounce causes a wrong match, while over-flagging only loses a match. So a later
debit blocks a credit on either sign alone, whatever its wording:
- it quotes the credit's bank reference, even if the amount differs (a bank may add charges);
- it has the same amount. If it could belong to several credits, all of them are blocked.
A credit that shows both signs is certain, and then the debit blocks nothing else.
"""

from .references import same_reference


def find_bounced(bank, references):
    """Return {credit id: reason} for credits that must not be matched."""
    credits = [(line, references.transaction_references_in(line.description))
               for line in bank.values() if line.amount > 0]
    blocked = {}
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
        for credit_id, (same_amount, same_ref) in (certain or signs).items():
            why = " and ".join(["same amount"] * same_amount + ["same reference"] * same_ref)
            blocked[credit_id] = f"reversed by {debit.id} ({why})"
    return blocked
