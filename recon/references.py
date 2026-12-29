"""Find the invoices that a piece of text refers to, by number, PO or description."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .names import squash
from .settings import NUMBER_LABEL

_NUMBERS = r"\d+(?![\d/-])(?:(?:[\s,&/]|\band\b)+\d+(?![\d/-]))*"
_SLASHED = r"\d+(?:/\d+)+(?![\d/-])"       # a list such as 0487/0499
_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
_LABELLED = re.compile(rf"{NUMBER_LABEL}({_NUMBERS}|{_SLASHED})", re.I)


def digit_runs(text):
    return re.findall(r"\d+", text)


def same_reference(a, b):
    """Bank references are often cut to their last digits, so compare from the end."""
    return a.endswith(b) or b.endswith(a)


@dataclass(frozen=True)
class Quoted:
    """An invoice number as written; the prefix is None if only the tail was given."""
    value: int
    prefix: str = None


class ReferenceIndex:
    def __init__(self, invoices):
        self._by_number = defaultdict(list)     # number after the last "/" -> invoices
        self._by_po = defaultdict(list)         # squashed PO -> invoices
        self._by_customer = defaultdict(list)
        prefixes = set()
        self._number_digits = 0     # longest invoice number in the data
        self._longest_digits = 0    # longest digit run in any invoice number or PO
        for inv in invoices.values():
            prefix, _, tail = inv.number.rpartition("/")
            if tail.isdigit():
                self._by_number[int(tail)].append(inv)
                self._number_digits = max(self._number_digits, len(tail))
            if prefix:
                prefixes.add(prefix)
            po = squash(inv.po)
            if po:
                self._by_po[po].append(inv)
            for run in digit_runs(tail + " " + inv.po):
                self._longest_digits = max(self._longest_digits, len(run))
            self._by_customer[inv.customer_id].append(inv)
        self._full = self._pattern(prefixes, "/")
        self._short = self._pattern({p.split("/")[0] for p in prefixes}, "[-/ ]?")

    @staticmethod
    def _pattern(prefixes, separator):
        options = "|".join(map(re.escape, sorted(prefixes, key=len, reverse=True))) or r"(?!)"
        return re.compile(rf"\b({options}){separator}({_NUMBERS})", re.I)

    def numbers_in(self, text):
        """Every invoice number quoted in the text, in order, without repeats."""
        found = {}
        for match in self._full.finditer(text):
            for n in self._plausible(match.group(2)):
                found[int(n)] = Quoted(int(n), match.group(1).upper())
        for pattern, group in ((self._short, 2), (_LABELLED, 1)):
            for match in pattern.finditer(text):
                for n in self._plausible(match.group(group)):
                    found.setdefault(int(n), Quoted(int(n)))
        return list(found.values())

    def _plausible(self, text):
        return [n for n in digit_runs(text) if len(n) <= self._number_digits]

    def bank_references_in(self, text):
        """Digit runs too long to be an invoice number or a PO, such as a UTR."""
        return tuple(n for n in digit_runs(text) if len(n) > self._longest_digits)

    def transaction_references_in(self, description):
        """Digit runs in a bank line that are too long to be an invoice number."""
        return tuple(n for n in digit_runs(description) if len(n) > self._number_digits)

    def lookup(self, quoted, shift=0):
        return [i for i in self._by_number.get(quoted.value + shift, [])
                if quoted.prefix is None
                or i.number.upper().rpartition("/")[0] == quoted.prefix]

    def numbers_of(self, customer_ids):
        """The numbers, after the last "/", of these customers' invoices."""
        tails = (i.number.rpartition("/")[2] for c in customer_ids for i in self._by_customer[c])
        return {int(t) for t in tails if t.isdigit()}

    def pos_in(self, text):
        """One list of possible invoices per complete PO written in the text."""
        tokens = re.findall(r"[A-Z0-9]+(?:[/-][A-Z0-9]+)*", text.upper())
        keys = dict.fromkeys(squash(t) for t in tokens)
        return [self._by_po[k] for k in keys if k in self._by_po]

    def whole_po_invoices(self, description):
        """Invoices whose complete PO is shown, with or without its separators."""
        parts = re.findall(r"[A-Z0-9]+", description.upper())
        runs = {"".join(parts[i:j]) for i in range(len(parts))
                for j in range(i + 1, len(parts) + 1)}
        return [inv for po in sorted(runs & self._by_po.keys()) for inv in self._by_po[po]]

    def po_invoices(self, description):
        """Invoices whose PO is shown whole, or cut to an ending that only one PO has."""
        whole = self.whole_po_invoices(description)
        if whole:
            return whole
        found = {}
        for token in re.findall(r"[A-Z0-9]+", description.upper()):
            if not token[-1].isdigit():
                continue
            hits = [po for po in self._by_po if po.endswith(token) or token.endswith(po)]
            if len(hits) == 1:
                found.update((i.id, i) for i in self._by_po[hits[0]])
        return list(found.values())

    def described_in(self, text, customer_ids):
        """Invoices described in words: "the July pallet hire invoice for Kolkata".

        Invoice descriptions read "<service> - <place> - <Mon YYYY>". If the email leaves out
        the month, every month is a possible answer and the amount and date must settle it.
        """
        text = text.lower()
        groups, any_month = defaultdict(list), defaultdict(list)
        for customer_id in customer_ids:
            for inv in self._by_customer[customer_id]:
                parts = [p.strip().lower() for p in inv.description.split(" - ")]
                if len(parts) != 3 or not all(parts):
                    continue
                service, place, month = parts
                if service in text and re.search(rf"\b{re.escape(place)}\b", text):
                    if re.search(rf"\b{re.escape(month[:3])}[a-z]*\b", text):
                        groups[inv.description.lower()].append(inv)
                    elif not re.search(rf"\b(?:{_MONTHS})[a-z]*\s+{re.escape(service)}", text):
                        any_month[service, place].append(inv)
        return list((groups or any_month).values())
