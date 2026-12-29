"""Matching rules, strongest evidence first.

Each rule reads the current State and yields Match and Held outcomes. The engine runs the
rules in the order of RULES and removes what each one settles before running the next. To
support a new payment pattern, write another rule and add it to RULES.

A Match needs independent clues that agree and exactly one possible answer. Held means the
rule applied but the evidence was incomplete or contradictory.
"""

from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations, product

from .money import explain_amount, explain_stated_difference
from .names import is_anonymous
from .references import digit_runs, same_reference
from .settings import BANK_FEE_INR, EARLIEST_DAYS, MAX_BATCH, SPLIT_DAYS, USUAL_LATEST_DAYS


@dataclass(frozen=True)
class Match:
    bank_ids: tuple
    invoice_ids: tuple
    rule: str
    evidence: tuple


@dataclass(frozen=True)
class Held:
    bank_id: str
    rule: str
    reason: str


class State:
    """What is still unsettled, plus facts about each bank line that never change."""

    def __init__(self, data, lines, names, references, advices):
        self.fx = data.fx
        self.bank = data.bank
        self.invoices = data.invoices
        self.contested = []     # proposals that claimed the same line or invoice
        self.references = references
        self.advices = advices
        self.lines = {b.id: b for b in lines}
        self.open = dict(data.invoices)
        self.by_customer = defaultdict(list)
        for inv in data.invoices.values():
            self.by_customer[inv.customer_id].append(inv)
        self.payers = {b.id: names.customers_in(b.description) for b in lines}
        self.quoted = {b.id: [references.lookup(q) for q in references.numbers_in(b.description)]
                       for b in lines}
        self.quoted_po = {b.id: references.po_invoices(b.description) for b in lines}

    def quotes_invoice(self, line):
        return bool(self.quoted[line.id] or self.quoted_po[line.id])


# --- Shared checks ----------------------------------------------------------------------

def _date_ok(line, inv):
    """Not too early. Lateness is unlimited, because callers also need a reference."""
    return inv.issued <= line.date and (line.date - inv.due).days >= EARLIEST_DAYS


def _in_usual_window(line, inv):
    return _date_ok(line, inv) and (line.date - inv.due).days <= USUAL_LATEST_DAYS


def _amount_is_distinctive(line, invoices, state):
    """Guard against repeated amounts, such as a fixed retainer.

    If the customer has other invoices for the same amount, a wrong reference would still
    find the "right" amount. The payment date must then point to this invoice alone.
    """
    for inv in invoices:
        twins = [t for t in state.by_customer[inv.customer_id]
                 if t.amount == inv.amount and t.currency == inv.currency and t not in invoices]
        if twins and (not _in_usual_window(line, inv)
                      or any(_in_usual_window(line, t) for t in twins)):
            return False
    return True


def _options(groups):
    """Every way to pick one invoice per group, all of one customer."""
    options = {}
    if not groups:
        return options
    for pick in product(*groups):
        if len({i.customer_id for i in pick}) == 1:
            unique = {i.id: i for i in pick}
            options[tuple(sorted(unique))] = tuple(unique.values())
    return options


def _bank_and_email_agree(ids, line, state):
    """The bank line quotes this invoice, and so does an email that states this very payment."""
    if not state.quotes_invoice(line) or not _agrees_with_bank_quote(ids, line, state):
        return False
    return any(advice.is_usable and ids in _options(advice.groups(state.references))
               and (_utr_confirms(advice, line, state)
                    or (line.date in advice.dates
                        and any(a.exact and a.equals(line.amount) for a in advice.amounts)))
               for advice in state.advices)


def _decide(rule, line, options, state, evidence, unmistakable=False):
    """Match only if exactly one option has the right amount and dates.

    An `unmistakable` reference is one where a slip would not produce another valid one.
    """
    fits = {}
    for ids, invoices in options.items():
        why = explain_amount(line, invoices, state.fx)
        if (why and all(i in state.open for i in ids)
                and all(_date_ok(line, i) for i in invoices)):
            fits[ids] = (invoices, why)
    if len(fits) != 1:
        reason = "several invoices fit" if fits else "amount or date does not fit the reference"
        return Held(line.id, rule, reason)
    (ids, (invoices, why)), = fits.items()
    if not (unmistakable or _amount_is_distinctive(line, invoices, state)
            or _bank_and_email_agree(ids, line, state)):
        return Held(line.id, rule, "same amount is billed repeatedly and the date is unclear")
    return Match((line.id,), ids, rule, (*evidence, why))


# --- Rule 1: the bank line itself quotes an invoice or a PO -----------------------------

def bank_reference_rule(state):
    for line in state.lines.values():
        payers = state.payers[line.id]
        if state.quoted[line.id]:
            rule = "invoice_number"
            if not payers:
                yield Held(line.id, rule, "payer not recognised")
                continue
            owned = [[i for i in g if i.customer_id in payers] for g in state.quoted[line.id]]
            if not all(owned):
                yield Held(line.id, rule,
                           "a quoted number is unknown or belongs to another customer")
                continue
            yield _decide(rule, line, _options(owned), state, ("invoice number", "payer name"))
        elif state.quoted_po[line.id]:
            rule = "po_number"
            owned = [i for i in state.quoted_po[line.id] if not payers or i.customer_id in payers]
            if not owned:
                yield Held(line.id, rule, "PO belongs to another customer")
                continue
            evidence = ("PO number", "payer name") if payers else ("PO number",)
            # Invoice numbers run in sequence, so a slip lands on a neighbour; POs do not.
            whole = bool(state.references.whole_po_invoices(line.description))
            yield _decide(rule, line, {(i.id,): (i,) for i in owned}, state, evidence, whole)


# --- Rule 2: an email says which invoices a bank line pays ------------------------------

def _utr_confirms(advice, line, state):
    """True or False if the bank line shows a reference to compare, otherwise None."""
    if any(same_reference(u, d) for u in advice.utrs for d in digit_runs(line.description)):
        return True
    if advice.utrs and state.references.bank_references_in(line.description):
        return False
    return None


def _paid_by_someone_else(advice, line, state):
    """A stranger's transfer, but the email gives its whole bank reference and exact amount."""
    shown = state.references.bank_references_in(line.description)
    return (any(u in shown for u in advice.utrs)
            and any(a.exact and a.equals(line.amount) for a in advice.amounts))


def _lines_for(advice, state):
    """Bank lines this email could be about, judged by payer, date and bank reference."""
    for line in state.lines.values():
        if not advice.near(line.date):
            continue
        payers = (state.payers[line.id]
                  or {i.customer_id for i in state.quoted_po[line.id]})     # a PO names its owner
        same_payer = payers & advice.payers if payers else is_anonymous(line.description)
        if same_payer and _utr_confirms(advice, line, state) is not False:
            yield line
        elif not payers and _paid_by_someone_else(advice, line, state):
            yield line


def _agrees_with_bank_quote(invoice_ids, line, state):
    quoted = [*state.quoted[line.id], *filter(None, [state.quoted_po[line.id]])]
    return all(any(i.id in invoice_ids for i in group) for group in quoted)


def _explain_with_email(line, invoices, advice, state):
    total = sum(i.amount for i in invoices)
    why = explain_amount(line, invoices, state.fx)
    if why:
        stated = (not advice.amounts
                  or any(a.equals(line.amount, BANK_FEE_INR) or a.equals(total)
                         for a in advice.amounts))
        return why if stated else None
    return explain_stated_difference(line, invoices, advice.amounts)


def _contradicted(invoice_ids, line, advice, state):
    """Another email about this very payment names different invoices, as a correction does."""
    for other in state.advices:
        if other is advice or not other.payers & advice.payers:
            continue
        confirms = _utr_confirms(other, line, state)
        same_payment = confirms or (
            confirms is None and line.date in other.dates
            and any(a.exact and a.equals(line.amount) for a in other.amounts))
        named = _options(other.groups(state.references))
        if (same_payment and (other.numbers or other.others)
                and tuple(sorted(invoice_ids)) not in named):
            return True
    return False


def email_rule(state):
    rule = "email"
    for advice in state.advices:
        if not advice.is_usable or advice.is_part:
            continue
        options = _options(advice.groups(state.references))
        if not options:
            continue
        fits = []
        for line in _lines_for(advice, state):
            for ids, invoices in options.items():
                why = _explain_with_email(line, invoices, advice, state)
                if (why and all(i in state.open for i in ids)
                        and all(_date_ok(line, i) for i in invoices)
                        and _agrees_with_bank_quote(ids, line, state)):
                    fits.append((line, ids, invoices, why))
        confirmed = [f for f in fits if _utr_confirms(advice, f[0], state)]
        fits = confirmed or fits
        if len(fits) != 1:
            for line in {f[0] for f in fits}:
                yield Held(line.id, rule, f"{advice.email_id} fits several payments or invoices")
            continue
        (line, ids, invoices, why), = fits
        if not (confirmed or _amount_is_distinctive(line, invoices, state)
                or _bank_and_email_agree(ids, line, state)):
            yield Held(line.id, rule, "same amount is billed repeatedly and the date is unclear")
            continue
        named = bool(state.payers[line.id])
        if not (confirmed or named or any(a.exact and a.equals(line.amount) for a in advice.amounts)
                or all(i.currency == "INR" for i in invoices)):
            # A converted amount is only known within the rate spread, so it proves little.
            yield Held(line.id, rule, f"{advice.email_id} gives no bank reference or rupee amount to confirm")
            continue
        if not (confirmed or named or advice.amounts or advice.dates):
            yield Held(line.id, rule, f"{advice.email_id} gives no amount, date or bank reference")
            continue
        if _contradicted(ids, line, advice, state):
            yield Held(line.id, rule, "emails about this payment name different invoices")
            continue
        evidence = [f"{advice.email_id} names the invoice"]
        evidence += ["payer name"] if named else []
        evidence += ["bank reference"] if confirmed else []
        evidence += [f"sender's numbers corrected by {advice.shift:+d}"] if advice.shift else []
        yield Match((line.id,), ids, rule, (*evidence, why))


# --- Rule 3: two bank lines pay one invoice ---------------------------------------------

@dataclass(frozen=True)
class Anchor:
    text: str
    from_email: bool


def _split_anchors(state):
    """{invoice id: {line id: Anchor}} for lines known to pay only part of an invoice.

    An email need not say "part": it names one invoice and states an exact, smaller amount.
    """
    anchors = defaultdict(dict)

    def add(line, inv, anchor):
        if (inv.id in state.open and inv.currency == "INR" and _date_ok(line, inv)
                and line.amount < inv.amount - BANK_FEE_INR):
            anchors[inv.id][line.id] = anchor

    for line in state.lines.values():
        if len(state.quoted[line.id]) == 1:
            owned = [i for i in state.quoted[line.id][0] if i.customer_id in state.payers[line.id]]
            if len(owned) == 1:
                add(line, owned[0], Anchor("bank line quotes the invoice", False))
    for advice in state.advices:
        if not (advice.is_usable and advice.amounts):
            continue
        options = _options(advice.groups(state.references)) 
        lines = [b for b in _lines_for(advice, state)
                 if any(a.equals(b.amount) and (a.exact or advice.is_part) for a in advice.amounts)]
        if len(options) == 1 and len(lines) == 1:
            (invoices,) = options.values()
            if len(invoices) == 1:
                add(lines[0], invoices[0], Anchor(f"{advice.email_id} names the invoice for part of it", True))
    return anchors


def split_rule(state):
    rule = "split"
    for invoice_id, known in _split_anchors(state).items():
        inv = state.open[invoice_id]
        days = [state.lines[i].date for i in known]
        if (len(known) > 2 and (max(days) - min(days)).days <= SPLIT_DAYS
                and round(sum(state.lines[i].amount for i in known) - inv.amount, 2) == 0):
            yield Match(tuple(sorted(known)), (invoice_id,), rule,
                        ("every part is named", "exact total"))
            continue
        pairs = {}
        for first_id in known:
            first = state.lines[first_id]
            for other in state.lines.values():
                if other.id == first_id or abs((other.date - first.date).days) > SPLIT_DAYS:
                    continue
                short = round(inv.amount - first.amount - other.amount, 2)
                named = inv.customer_id in state.payers[other.id]
                if other.id in known:
                    ok = 0 <= short <= BANK_FEE_INR
                elif state.quotes_invoice(other) or other.date < inv.issued:
                    ok = False
                elif named:
                    ok = (0 <= short <= BANK_FEE_INR
                          and not name_options(other, state, state.open))
                else:   # nothing names the payer: need an email and an exact remainder
                    ok = (short == 0 and is_anonymous(other.description)
                          and known[first_id].from_email)
                if ok:
                    pairs[tuple(sorted((first_id, other.id)))] = (first_id, short)
        if len(pairs) == 1:
            (ids, (first_id, short)), = pairs.items()
            total = "exact total" if short == 0 else f"bank fee {short:.2f}"
            yield Match(ids, (invoice_id,), rule, (known[first_id].text, total))
        else:
            reason = "several other parts fit" if pairs else "the other part was not found"
            for line_id in known:
                yield Held(line_id, rule, reason)


# --- Rule 4: the payer's name, the amount and the date point to one answer --------------

def name_options(line, state, open_invoices):
    """{invoice ids: reason} for every way the named payer's open invoices fit the line."""
    fits = {}
    for payer in state.payers[line.id]:
        pool = [i for i in state.by_customer[payer]
                if i.id in open_invoices and _in_usual_window(line, i)]
        for size in range(1, MAX_BATCH + 1):
            for invoices in combinations(pool, size):
                why = explain_amount(line, invoices, state.fx)
                if why:
                    fits[tuple(sorted(i.id for i in invoices))] = why
    return fits


def is_unnamed(line, state):
    """The bank line shows neither a payer nor an invoice."""
    return (is_anonymous(line.description) and not state.payers[line.id]
            and not state.quotes_invoice(line))


def exact_amount_options(line, state, open_invoices):
    """Sets of one customer's invoices that equal the line to the paisa, single ones first.

    Nothing but the amount links these, so fees and exchange rates get no allowance.
    """
    pools = [[i for i in invoices if i.id in open_invoices and i.currency == "INR"
              and _in_usual_window(line, i)] for invoices in state.by_customer.values()]
    for sizes in ((1,), range(2, MAX_BATCH + 1)):
        found = {tuple(sorted(i.id for i in invoices))
                 for pool in pools for size in sizes for invoices in combinations(pool, size)
                 if round(sum(i.amount for i in invoices) - line.amount, 2) == 0}
        if found:
            return found
    return set()


def has_unconfirmed_email(line, state):
    """An email states this exact payment, but no earlier rule could confirm what it says."""
    payers = state.payers[line.id]
    return any(_utr_confirms(advice, line, state)
               or ((advice.payers & payers if payers else advice.near(line.date))
                   and any(a.exact and a.equals(line.amount) for a in advice.amounts))
               for advice in state.advices)


def name_rule(state):
    rule = "name_and_amount"
    for line in state.lines.values():
        if not state.payers[line.id] or state.quotes_invoice(line):
            continue
        fits = name_options(line, state, state.open)
        if not fits:
            continue
        if len(fits) > 1:
            yield Held(line.id, rule, "several invoices fit")
            continue
        (ids, why), = fits.items()
        if has_unconfirmed_email(line, state):
            yield Held(line.id, rule, "an email about this payment could not be confirmed")
        else:
            yield Match((line.id,), ids, rule, ("payer name", "only invoices that fit", why))


RULES = (bank_reference_rule, email_rule, split_rule, name_rule)

# Rules whose evidence names the invoice itself.
PROVEN_RULES = frozenset({"invoice_number", "po_number", "email"})
