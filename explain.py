"""Show why each bank line was matched or held:  python explain.py [data_dir]"""

import sys

from recon.data import load
from recon.decide import decide
from llm import LLM
from recon.engine import run_rules
from recon.scans import with_scans
from run import DEFAULT_PRICES

data_dir = sys.argv[1] if len(sys.argv) > 1 else "data"
# Scans need OPENROUTER_API_KEY; replies are shared with run.py through its cache.
data = with_scans(load(data_dir), data_dir, LLM(cache_path=".llm_cache.jsonl"))
matches, held, state = run_rules(data)
matches, reviews = decide(matches, state, DEFAULT_PRICES)
done = {b for g in (*matches, *reviews) for b in g.bank_ids}
held = [h for h in held if h.bank_id not in done]
print(f"MATCHED at default prices ({len(matches)})")
for m in matches:
    for b in m.bank_ids:
        print(f"  {b} {data.bank[b].description}  ->  {', '.join(m.invoice_ids)}")
    print(f"      {m.rule}: {'; '.join(m.evidence)}")
print(f"\nREVIEW at default prices ({len(reviews)})")
for g in reviews:
    for b in g.bank_ids:
        print(f"  {b} {data.bank[b].description}  ->  {', '.join(g.invoice_ids)}")
    print(f"      {g.reason}; {g.chance:.0%} estimated chance")
print(f"\nHELD ({len(held)})")
for h in held:
    print(f"  {h.bank_id} {data.bank[h.bank_id].description}\n      {h.rule}: {h.reason}")
