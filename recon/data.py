"""Typed records, and loading them from the data folder."""

import csv
import os
import re
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    aliases: tuple
    notes: str


@dataclass(frozen=True)
class Invoice:
    id: str
    customer_id: str
    number: str
    po: str
    amount: float
    currency: str
    issued: date
    due: date
    description: str = ""


@dataclass(frozen=True)
class BankLine:
    id: str
    date: date
    description: str
    amount: float


@dataclass(frozen=True)
class Email:
    id: str
    sent: date          # None if the header is missing or unreadable
    attachment: str     # file name, or ""
    text: str           # body, without headers
    standard: str = ""  # a vague email rewritten in our standard form by a language model


@dataclass(frozen=True)
class Dataset:
    customers: dict
    invoices: dict
    bank: dict
    fx: dict  # (currency, date) -> INR per unit
    emails: tuple = ()


def _rows(data_dir, name):
    with open(os.path.join(data_dir, name), encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _emails(data_dir):
    folder = os.path.join(data_dir, "remittances")
    if not os.path.isdir(folder):
        return
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".txt"):
            continue
        with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as f:
            head, _, body = f.read().partition("\n\n")
        headers = dict(re.findall(r"^([\w-]+):\s*(.*?)\s*$", head, re.M))
        try:
            sent = date.fromisoformat(headers.get("Date", "")[:10])
        except ValueError:
            sent = None
        yield Email(name[:-len(".txt")], sent, headers.get("Attachment", ""), body)


def load(data_dir):
    day = date.fromisoformat
    customers = {r["customer_id"]: Customer(
        r["customer_id"], r["legal_name"],
        tuple(a.strip() for a in (r["known_aliases"] or "").split(";") if a.strip()),
        r["notes"] or "") for r in _rows(data_dir, "customers.csv")}
    invoices = {r["invoice_id"]: Invoice(
        r["invoice_id"], r["customer_id"], r["invoice_no"], r["po_number"] or "",
        float(r["amount"]), r["currency"], day(r["invoice_date"]), day(r["due_date"]),
        r["description"] or "")
        for r in _rows(data_dir, "invoices.csv")}
    bank = {r["txn_id"]: BankLine(
        r["txn_id"], day(r["date"]), r["description"], float(r["amount_inr"]))
        for r in _rows(data_dir, "bank.csv")}
    fx = {(r["currency"], day(r["date"])): float(r["inr_per_unit"])
          for r in _rows(data_dir, "fx_rates.csv")}
    return Dataset(customers, invoices, bank, fx, tuple(_emails(data_dir)))
