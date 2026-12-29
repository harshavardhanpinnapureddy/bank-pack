"""Rewrite vague emails in the standard form that the patterns in emails.py can read.

An email is vague if the patterns find no invoice in it, find nothing to confirm the payment
with, or see wording such as "ignore" that can change the meaning.

The model sees one email and nothing else: no invoices, bank lines or customers, so it has
nothing to guess from. A rewrite containing a number that is not in the email is dropped, and
the email is then read as it was written. The rules still decide every match.
"""

import re
from collections import Counter
from dataclasses import replace

from .llm_pool import ask_all
from .money import amounts_in
from .names import NameIndex
from .references import ReferenceIndex, digit_runs
from .settings import NEEDS_JUDGEMENT, NOT_YET_PAID

NO_PAYMENT = "NO PAYMENT"

PROMPT = f"""Rewrite this customer's email to a supplier in our standard form:

Payment has been made.
Invoice: <number, or several separated by commas>
PO: <purchase order number>
Bill for: <description of the bill>
Amount: <currency and amount paid>
Date: <payment date>
UTR: <bank reference>
Difference: <currency and amount> <reason>

Rules:
- Copy every number, date and amount with exactly the digits in the email. Never calculate,
  complete, correct or add one. Write a currency amount as INR, or Rs. with lakh or crore.
- "Invoice" is the number that says what was paid for. Customers have their own words for an
  invoice, or none: judge by the number's role, and leave their word out. Keep its prefix.
- Use "Bill for" only if they give no number, and copy their description word for word.
- If the email corrects an earlier mistake, use only the corrected details.
- "Difference" is any discount, tax, credit note, interest or extra amount.
- Leave out each line the email says nothing about.
- Reply only {NO_PAYMENT} if the email does not report a completed payment of an invoice: for
  example a promise, a failed or disputed payment, a payment made twice, a refund, a deposit,
  an advance, or another subject.

Email:
"""


def with_clear_emails(data, llm, deadline):
    """The same data, with a standard version added to each vague email."""
    names, references = NameIndex(data.customers), ReferenceIndex(data.invoices)
    vague = {e.id: e for e in data.emails if is_vague(e, names, references)}
    replies = ask_all({k: {"prompt": PROMPT + e.text} for k, e in vague.items()}, llm, deadline)
    return replace(data, emails=tuple(
        replace(e, standard=checked(replies[e.id], e.text)) if e.id in replies else e
        for e in data.emails))


def is_vague(email, names, references):
    text = email.text
    payers = names.customers_in(text)
    if not payers or not re.search(r"\d", text) or NOT_YET_PAID.search(text):
        return False
    named = (references.numbers_in(text) or references.pos_in(text)
             or references.described_in(text, payers))
    confirmable = amounts_in(text) or references.bank_references_in(text)
    return not named or not confirmable or bool(NEEDS_JUDGEMENT.search(text))


def checked(reply, text):
    """The rewrite, or "" if it reports no payment or holds a number the email does not."""
    reply = reply.strip()
    if NO_PAYMENT in reply.upper() or Counter(digit_runs(reply)) - Counter(digit_runs(text)):
        return ""
    return reply
