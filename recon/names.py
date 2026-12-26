"""Recognise which customers a piece of text names.

Banks truncate names and drop spaces ("ACMEWIDG" for "Acme Widgets Pvt Ltd"), so names are
compared as squashed prefixes. A prefix must reach into the second word, because first
words are often shared. Customers that tie for the longest prefix are all returned.
"""

import re

from .settings import CHANNEL_WORDS

_QUOTED_NAME = re.compile(r"['\"‘“]([^'\"‘’“”]+)['\"’”]")    # trading names in contract notes


def squash(text):
    return re.sub(r"[^A-Z0-9]", "", text.upper())


def is_anonymous(description):
    """True if a bank description says nothing about who paid."""
    words = re.findall(r"[A-Z]{2,}", description.upper())
    return all(w in CHANNEL_WORDS for w in words)


class NameIndex:
    def __init__(self, customers):
        self._names = set()  # (squashed name, shortest usable prefix, customer id)
        for c in customers.values():
            for name in (c.name, *c.aliases, *_QUOTED_NAME.findall(c.notes)):
                words = [w for w in map(squash, name.split()) if w]
                if words:
                    shortest = len(words[0]) + (len(words) > 1)
                    self._names.add(("".join(words), shortest, c.id))

    def customers_in(self, text):
        text = squash(text)
        best, found = 0, set()
        for name, shortest, customer_id in self._names:
            length = self._matched_prefix(name, shortest, text)
            if length > best:
                best, found = length, {customer_id}
            elif length and length == best:
                found.add(customer_id)
        return found

    @staticmethod
    def _matched_prefix(name, shortest, text):
        if name[:shortest] not in text:
            return 0
        length = len(name)
        while name[:length] not in text:
            length -= 1
        return length
