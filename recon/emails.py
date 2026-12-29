"""Turn customer emails into structured payment advice.

An advice is a clue, never proof: the rules only use it to explain a real bank line.
"""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta

from .money import amounts_in
from .settings import BANK_FEE_INR, NEEDS_JUDGEMENT, NOT_YET_PAID, PART_PAYMENT

_MONTHS = {m: n for n, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MONTH = "|".join(_MONTHS)
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


@dataclass(frozen=True)
class Advice:
    email_id: str
    sent: date
    payers: frozenset
    numbers: tuple          # Quoted invoice numbers
    others: tuple           # groups of invoices found by PO or description
    amounts: tuple
    dates: tuple            # payment dates stated in the text
    utrs: tuple
    is_part: bool
    is_usable: bool         # False if not paid yet, or if it needs human judgement
    shift: int = 0          # correction for a sender who misnumbers invoices

    def groups(self, references):
        """One list of the payer's own invoices per thing quoted; an empty list is a misfit."""
        quoted = [references.lookup(q, self.shift) for q in self.numbers]
        return [[i for i in g if i.customer_id in self.payers] for g in (*quoted, *self.others)]

    def near(self, day):
        """The day fits what the email says; with no stated date, it was already paid."""
        return day in self.dates if self.dates else day <= self.sent


def read_advices(emails, names, references):
    advices = []
    for email in emails:
        payers = names.customers_in(email.text)
        if email.sent and payers:
            text = email.standard or email.text
            advices.append(Advice(
                email.id, email.sent, frozenset(payers),
                tuple(references.numbers_in(text)),
                tuple(references.pos_in(text) + references.described_in(text, payers)),
                amounts_in(text), _dates_in(text, email.sent),
                references.bank_references_in(text),
                bool(PART_PAYMENT.search(email.text)),
                bool(email.standard)
                or not (NOT_YET_PAID.search(text) or NEEDS_JUDGEMENT.search(text))))
    return _correct_misnumbering(advices, references)


def _dates_in(text, sent):
    """Dates such as 2026-08-23, 23/08/2026, 23.08.26, 23 Aug, Aug 23, Friday or yesterday."""
    found = []

    def add(year, month, day):
        try:
            found.append(date(int(year), int(month), int(day)))
        except ValueError:
            pass

    for y, m, d in re.findall(r"\b(\d{4})-(\d\d)-(\d\d)\b", text):
        add(y, m, d)
    for d, _, m, y in re.findall(r"\b(\d\d?)([/.-])(\d\d?)\2(\d{4}|\d\d)\b", text):
        add(int(y) + (sent.year // 100 * 100 if len(y) == 2 else 0), m, d)
    day_first = re.findall(rf"\b(\d\d?) ({_MONTH})[a-z]*\b", text, re.I)
    month_first = re.findall(rf"\b({_MONTH})[a-z]*\.? (\d\d?)\b", text, re.I)
    for d, m in (*day_first, *((d, m) for m, d in month_first)):
        month = _MONTHS[m.lower()]
        add(sent.year - (month > sent.month), month, d)     # emails describe past payments
    for weekday, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", text, re.I):
            found.append(sent - timedelta(days=(sent.weekday() - weekday) % 7))
    if re.search(r"\byesterday\b", text, re.I):
        found.append(sent - timedelta(days=1))
    if re.search(r"\btoday\b", text, re.I):
        found.append(sent)
    return tuple(found)


def _correct_misnumbering(advices, references):
    """Learn senders whose quoted numbers are always off by the same amount.

    A shift is trusted only if it repeats: every email from the sender that states numbers
    and an amount must fit it, and it must be the only shift that fits them all.
    """
    by_sender = defaultdict(list)
    for a in advices:
        if a.numbers and a.amounts and a.is_usable and not a.is_part and len(a.payers) == 1:
            by_sender[a.payers].append(a)

    learned = {}
    for payers, group in by_sender.items():
        common = set.intersection(*(_fitting_shifts(a, references) for a in group))
        if len(group) > 1 and len(common) == 1:
            learned[payers] = common.pop()
    return [replace(a, shift=learned.get(a.payers, 0)) for a in advices]


def _fitting_shifts(advice, references):
    """Shifts that turn the quoted numbers into the payer's invoices for a stated amount."""
    first = advice.numbers[0].value
    own = references.numbers_of(advice.payers)
    return {n - first for n in own if _amount_fits_shift(advice, n - first, references)}


def _amount_fits_shift(advice, shift, references):
    groups = replace(advice, shift=shift, others=()).groups(references)
    if any(len(g) != 1 for g in groups):
        return False
    total = sum(g[0].amount for g in groups)
    if any(a.equals(total, BANK_FEE_INR) for a in advice.amounts):
        return True
    # A discount, credit note or rounding: two stated figures that lead back to the total.
    exact = [a for a in advice.amounts if a.exact]
    return any(paid.equals(total + sign * other.value)
               for paid in exact for other in exact if other is not paid for sign in (1, -1))
