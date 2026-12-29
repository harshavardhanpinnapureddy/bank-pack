"""Business terms from the brief, and the vocabulary used to read free text.

Every number here is stated in the README. Anything else the rules need, such as how long
an invoice number is, is read from the data. Nothing refers to a particular customer.
"""

import re

# --- Business terms stated in the brief -------------------------------------------------
BANK_FEE_INR = 50.0
GATEWAY_FEE = 0.025
FX_SPREAD = 0.005
FX_RATE_OFFSETS = (0, -1, 1)        # days around the payment date
EARLIEST_DAYS = -3                  # relative to the due date
USUAL_LATEST_DAYS = 15
SPLIT_DAYS = 30
MAX_BATCH = 4
GATEWAYS = re.compile(r"\b(payu|razorpay|rzp|ccavenue|cashfree)", re.I)

# --- Wording ---------------------------------------------------------------------------
NUMBER_LABEL = r"(?:#|\bbill\b|\binv(?:oices?)?\b|\bref\b)[\s.:#-]*(?:no\b|number\b)?[\s.:#-]*"

# Words that say how money moved, not who sent it.
CHANNEL_WORDS = frozenset(
    "NEFT RTGS IMPS UPI ACH NACH ECS INWARD BY CLG CLEARING CHQ CHEQUE CR CREDIT TRF "
    "TRANSFER PMT PAYMENT REF UTR".split())

# A debit that takes back an earlier credit.
REVERSAL_WORDS = re.compile(
    r"\b(?:return\w*|rtn|revers\w*|rev|dishono\w*|bounced?|reject\w*|unpaid|recall\w*)\b", re.I)

# --- Meaning of emails ------------------------------------------------------------------
NOT_YET_PAID = re.compile(
    r"\bwill be (?:released|paid|processed|made|transferred|remitted|credited|sent)"
    r"|\bapproved\b|\bcoming days\b|\bscheduled\b|\bnext week\b|\bshall (?:be|pay)\b"
    r"|\bwill (?:pay|release|transfer|remit)\b", re.I)
PART_PAYMENT = re.compile(
    r"\bpart \d+ of \d+|\b(?:final|first|second|last) (?:part|half|instal?ment|tranche)\b"
    r"|\bpart(?:ial)?[- ]payment\b|\bbalance (?:to|will|shall)\b"
    r"|\bremaining (?:amount|balance|payment)\b|\binstal?ments?\b", re.I)
NEEDS_JUDGEMENT = re.compile(
    r"\b(?:advance (?:payment|against|for)|on account|on behalf|excess|overpa\w+|duplicate"
    r"|twice|ignore|cancel\w*|dispute\w*|on hold|stop payment|bounced|returned|failed|refund\w*"
    r"|credit note|instead of|by mistake|wrongly|third[- ]party)\b", re.I)

# --- Language model: reads scans and unusual emails, never decides a match ---------------
LLM_MODEL = "openai/gpt-6-luna"
LLM_MAX_TOKENS = 4000       # the model's own reasoning counts too; only tokens used are billed
LLM_WORKERS = 32
LLM_SECONDS = 150           # for all calls together: half of the README's 5-minute limit
