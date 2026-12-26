"""Show why each bank line was matched or held:  python explain.py [data_dir]"""

import sys

from recon.data import load
from recon.engine import run_rules
from recon.review import suggest_reviews
from run import DEFAULT_PRICES

data = load(sys.argv[1] if len(sys.argv) > 1 else "data")
matches, held, state = run_rules(data)
reviews = suggest_reviews(state, DEFAULT_PRICES)
reviewed = {b for g in reviews for b in g.bank_ids}
held = [h for h in held if h.bank_id not in reviewed]
print(f"MATCHED ({len(matches)})")
for m in matches:
    for b in m.bank_ids:
        print(f"  {b} {data.bank[b].description}  ->  {', '.join(m.invoice_ids)}")
    print(f"      {m.rule}: {'; '.join(m.evidence)}")
print(f"\nREVIEW at default prices ({len(reviews)})")
for g in reviews:
    for b in g.bank_ids:
        print(f"  {b} {data.bank[b].description}  ->  {', '.join(g.invoice_ids)}")
    print(f"      {g.reason}; {g.chance:.0%} by number of possible answers")
print(f"\nHELD ({len(held)})")
for h in held:
    print(f"  {h.bank_id} {data.bank[h.bank_id].description}\n      {h.rule}: {h.reason}")
