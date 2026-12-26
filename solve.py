"""Entry point: match bank lines to the invoices they settle."""

from recon.data import load
from recon.engine import run_rules
from recon.review import suggest_reviews


def solve(data_dir, prices, llm):
    matches, _held, state = run_rules(load(data_dir))
    return {"matches": _groups(matches),
            "needs_review": _groups(suggest_reviews(state, prices))}


def _groups(found):
    return [{"bank_ids": list(g.bank_ids), "invoice_ids": list(g.invoice_ids)} for g in found]
