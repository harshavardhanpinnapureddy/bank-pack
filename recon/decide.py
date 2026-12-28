"""Match, ask a person, or leave alone: whichever is worth most under the price sheet.

Only a rule can propose a match. A best guess, however likely, goes to a person at most,
because nothing in the bank line or an email says who paid or what for.
"""

from .confidence import NAME, measure
from .review import Guess, guesses
from .rules import PROVEN_RULES


def decide(matches, state, prices):
    """Return (matches, reviews), using each bank line and invoice at most once."""
    trust = measure(matches, state)
    final, candidates = [], []
    for m in matches:
        if m.rule in PROVEN_RULES or len(m.bank_ids) > 1:
            final.append(m)
        else:
            candidates.append(Guess(m.bank_ids, m.invoice_ids, trust[NAME], m.evidence[-1], m))
    for g in guesses(state):
        candidates.append(g if g.clue is None else g.scaled(trust[g.clue]))

    used, reviews = set(), []
    for g in sorted(candidates, key=lambda g: -g.chance):      # ties: earliest payment
        ids = {*g.bank_ids, *g.invoice_ids}
        if ids & used:
            continue
        match_value = (g.chance * prices["correct_match"] + (1 - g.chance) * prices["wrong_match"]
                       if g.match else 0)
        review_value = prices["review"] + g.chance * prices["review_was_right_bonus"]
        if max(match_value, review_value) <= 0:
            continue
        used |= ids
        if match_value > review_value:
            final.append(g.match)
        else:
            reviews.append(g)
    return final, reviews
