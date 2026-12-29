"""Read scanned payment advices with a language model.

The model only copies out the text on the image. That text joins the email it came with, and
the usual rules decide whether it proves anything. A scan that cannot be read adds nothing.
"""

import os
import re
from dataclasses import replace

from .llm_pool import ask_all

PROMPT = """Copy out all the text in this payment document, exactly as printed, line by line.
Keep every digit, slash, comma and currency sign as shown. Do not correct, explain or add anything.
Write [?] in place of any character you cannot read clearly. Reply with the text only."""

# "2.  KS-0541": the row number is layout, and must not be read as another invoice number.
_ROW_NUMBER = re.compile(r"^[ \t]*\d{1,2}[.)][ \t]+", re.M)


def with_scans(data, data_dir, llm, deadline):
    """The same data, with the text of each readable scan added to its email."""
    folder = os.path.join(data_dir, "remittances")
    paths = {e.id: os.path.join(folder, os.path.basename(e.attachment))
             for e in data.emails if e.attachment}
    replies = ask_all({k: {"prompt": PROMPT, "images": [p]}
                       for k, p in paths.items() if os.path.isfile(p)}, llm, deadline)
    found = {k: _ROW_NUMBER.sub("", text).strip() for k, text in replies.items()}
    return replace(data, emails=tuple(
        replace(e, text=f"{e.text}\n{found[e.id]}") if found.get(e.id) else e
        for e in data.emails))
