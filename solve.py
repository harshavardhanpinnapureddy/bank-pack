"""Entry point: match bank lines to the invoices they settle."""

from recon.decide import decide
from recon.engine import run_rules
from recon.evidence import gather


def solve(data_dir, prices, llm):
    matches, _held, state = run_rules(gather(data_dir, llm))
    matches, reviews = decide(matches, state, prices)
    return {"matches": _groups(matches), "needs_review": _groups(reviews)}


def _groups(found):
    return [{"bank_ids": list(g.bank_ids), "invoice_ids": list(g.invoice_ids)} for g in found]
