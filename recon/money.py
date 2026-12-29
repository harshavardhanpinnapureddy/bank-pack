"""Does a bank amount pay a set of invoices, allowing only known or stated differences?"""

import re
from dataclasses import dataclass
from datetime import timedelta

from .settings import BANK_FEE_INR, FX_RATE_OFFSETS, FX_SPREAD, GATEWAY_FEE, GATEWAYS

_UNITS = {"lakh": 1e5, "lac": 1e5, "crore": 1e7}
_AMOUNT = re.compile(
    r"(?:\bINR|\bRs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)\s*(lakh|lac|crore)?s?\b", re.I)
_AMOUNT_THEN_CURRENCY = re.compile(
    r"(?<![\d,.])(\d[\d,]*(?:\.\d+)?)\s*(lakh|lac|crore)?s?\s*(?:rupees|INR)\b", re.I)


@dataclass(frozen=True)
class Amount:
    value: float
    slack: float  # half the last digit shown, when written in lakh or crore

    @property
    def exact(self):
        return self.slack == 0

    def equals(self, other, tolerance=0):
        return round(abs(self.value - other), 2) <= self.slack + tolerance


def amounts_in(text):
    """Rupee amounts written in free text: Rs.1,80,459.76, 6,973.77 rupees, or ₹0.52 lakh."""
    found = []
    for number, unit in _AMOUNT.findall(text) + _AMOUNT_THEN_CURRENCY.findall(text):
        number = number.replace(",", "")
        scale = _UNITS[unit.lower()] if unit else 1
        decimals = len(number.partition(".")[2])
        slack = 0.5 * 10 ** -decimals * scale if unit else 0
        found.append(Amount(float(number) * scale, slack))
    return tuple(dict.fromkeys(found))


def explain_amount(line, invoices, fx):
    """Return why line.amount pays exactly these invoices, or None if it does not."""
    currencies = {i.currency for i in invoices}
    if len(currencies) != 1:
        return None
    currency, total = currencies.pop(), sum(i.amount for i in invoices)
    if currency != "INR":
        return _explain_fx(line, currency, total, fx)
    short = round(total - line.amount, 2)
    if short == 0:
        return "exact amount"
    if GATEWAYS.search(line.description):
        return f"gateway fee {short:.2f}" if 0 < short <= GATEWAY_FEE * total else None
    return f"bank fee {short:.2f}" if 0 < short <= BANK_FEE_INR else None


def _explain_fx(line, currency, total, fx):
    for offset in FX_RATE_OFFSETS:
        rate = fx.get((currency, line.date + timedelta(days=offset)))
        if rate is None:
            continue
        gross = total * rate
        short = round(gross - line.amount, 2)
        if 0 <= short <= FX_SPREAD * gross + BANK_FEE_INR:
            return f"{currency} at {rate}, short {short:.2f}"
    return None


def explain_stated_difference(line, invoices, stated):
    """A payment may differ from the bill if an email gives the figures and they add up.

    `stated` must hold the amount received, which may be rounded ("0.70 lakh"), plus the exact
    invoice total or the exact difference.
    The reason does not matter: a discount, tax, a credit note, interest or rounding up.
    """
    if any(i.currency != "INR" for i in invoices):
        return None
    exact = [a for a in stated if a.exact]
    total = sum(i.amount for i in invoices)
    difference = round(line.amount - total, 2)
    # Two separate figures: half of a bill is not also its own "difference".
    if difference and any(paid.equals(line.amount)
                          and (other.equals(total) or other.equals(abs(difference)))
                          for paid in stated for other in exact if other is not paid):
        return f"difference of {difference:+.2f} stated in the email"
    return None
