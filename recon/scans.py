"""Read scanned payment advices with a language model.

The model only copies out the text on the image. That text joins the email it came with, and
the usual rules decide whether it proves anything. A scan that cannot be read adds nothing.
"""

import os
import queue
import re
import threading
import time
from dataclasses import replace

from .settings import SCAN_MAX_TOKENS, SCAN_MODEL, SCAN_SECONDS, SCAN_WORKERS

PROMPT = """Copy out all the text in this payment document, exactly as printed, line by line.
Keep every digit, slash, comma and currency sign as shown. Do not correct, explain or add anything.
Write [?] in place of any character you cannot read clearly. Reply with the text only."""

# "2.  KS-0541": the row number is layout, and must not be read as another invoice number.
_ROW_NUMBER = re.compile(r"^[ \t]*\d{1,2}[.)][ \t]+", re.M)


def with_scans(data, data_dir, llm):
    """The same data, with the text of each readable scan added to its email."""
    folder = os.path.join(data_dir, "remittances")
    paths = {e.id: os.path.join(folder, os.path.basename(e.attachment))
             for e in data.emails if e.attachment}
    found = _read_all({k: p for k, p in paths.items() if os.path.isfile(p)}, llm)
    return replace(data, emails=tuple(
        replace(e, text=f"{e.text}\n{found[e.id]}") if found.get(e.id) else e
        for e in data.emails))


def _read_all(paths, llm):
    """Read scans in parallel, keeping whatever has arrived when the time is up."""
    if llm is None or not paths:
        return {}
    todo, done = queue.SimpleQueue(), queue.SimpleQueue()
    for item in paths.items():
        todo.put(item)
    deadline = time.monotonic() + SCAN_SECONDS

    def work():
        while time.monotonic() < deadline:
            try:
                email_id, path = todo.get_nowait()
            except queue.Empty:
                return
            try:
                text = llm.complete(PROMPT, model=SCAN_MODEL, max_tokens=SCAN_MAX_TOKENS,
                                    images=[path])
            except Exception:       # no key, budget spent, network: carry on without this scan
                text = ""
            done.put((email_id, text))

    # Daemon threads: a stuck request must not hold up the result.
    for _ in range(min(SCAN_WORKERS, len(paths))):
        threading.Thread(target=work, daemon=True).start()
    found = {}
    for _ in paths:
        try:
            email_id, text = done.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            break
        found[email_id] = _ROW_NUMBER.sub("", text).strip()
    return found
