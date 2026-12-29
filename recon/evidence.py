"""Gather everything the rules may use: the data files, scans and hard-to-read emails."""

import time

from .data import load
from .reader import with_clear_emails
from .scans import with_scans
from .settings import LLM_SECONDS


def gather(data_dir, llm):
    deadline = time.monotonic() + LLM_SECONDS
    data = with_scans(load(data_dir), data_dir, llm, deadline)
    return with_clear_emails(data, llm, deadline)
