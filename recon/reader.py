"""Ask a language model for the invoice numbers in emails our patterns cannot read.

The model sees one email and nothing else: no invoices, bank lines or customers, so it has
nothing to guess from. It may only quote, and a quote that is not in the email is dropped.
The number it finds is then treated like any other quoted number and must pass every rule.
"""

import json
import re
from dataclasses import replace

from .llm_pool import ask_all
from .names import NameIndex
from .references import ReferenceIndex, digit_runs

PROMPT = """Below is an email from a customer to a supplier. Report only what it says.

Reply with JSON: {"status": "...", "invoice_numbers": ["..."]}

status is one of:
- "paid": it says a payment has been made against one or more of the supplier's invoices
- "not_paid": the payment is only planned, promised, in process, stopped or failed
- "not_an_invoice": the money is a deposit, advance or anything else not meant for an invoice
- "other": the email is not about a payment

invoice_numbers: the number of each bill the payment is for, copied exactly as written.
Customers use their own words for a bill, or none, so judge by its role: it is the number that
says what was paid for. Leave out amounts, dates, bank references (UTR), purchase orders, phone
numbers and quantities. Use [] if no number has that role. Never complete or correct a number.

Email:
"""


def with_read_emails(data, llm, deadline):
    """The same data, with invoice numbers the patterns missed added to their emails."""
    names, references = NameIndex(data.customers), ReferenceIndex(data.invoices)
    unread = {e.id: e for e in data.emails if _is_unread(e, names, references)}
    replies = ask_all({k: {"prompt": PROMPT + e.text, "json_mode": True}
                       for k, e in unread.items()}, llm, deadline)
    found = {k: quoted_numbers(reply, unread[k].text) for k, reply in replies.items()}
    return replace(data, emails=tuple(
        replace(e, text="\n".join([e.text, *(f"invoice {n}" for n in found[e.id])]))
        if found.get(e.id) else e for e in data.emails))


def _is_unread(email, names, references):
    """It has digits, so it may quote an invoice, but the patterns found no reference."""
    payers = names.customers_in(email.text)
    return bool(payers and re.search(r"\d", email.text)
                and not references.numbers_in(email.text) and not references.pos_in(email.text)
                and not references.described_in(email.text, payers))


def quoted_numbers(reply, text):
    """The invoice numbers in a reply that says "paid", if every one is really in the email."""
    try:
        answer = json.loads(reply)
        status, quotes = answer["status"], answer["invoice_numbers"]
    except (ValueError, KeyError, TypeError):
        return []
    if status != "paid" or not isinstance(quotes, list):
        return []
    in_text, numbers = set(digit_runs(text)), []
    for quote in quotes:
        runs = digit_runs(quote) if isinstance(quote, str) else []
        if not runs or quote not in text or runs[-1] not in in_text:
            return []       # one invented quote makes the whole reply untrustworthy
        numbers.append(runs[-1])
    return numbers
