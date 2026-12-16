"""Duplicate *candidates* for human review.

Nothing here deletes or merges a row. In sales data the same phone number
is often a genuine repeat customer, so every pair is reported with the
reason it was flagged and a person decides.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from itertools import combinations

FUZZY_NAME_THRESHOLD = 0.88


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def find_duplicate_candidates(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Return one dict per flagged pair of clean rows.

    A pair is flagged when the canonical phone matches, the email matches,
    the names are very similar within the same city, or phone + date +
    amount all match (a possible double-entered order).
    """
    candidates: list[dict[str, str]] = []
    for a, b in combinations(rows, 2):
        reasons: list[str] = []
        if a["phone"] and a["phone"] == b["phone"]:
            reasons.append("same_phone")
            if a["order_date"] == b["order_date"] and a["amount_pkr"] == b["amount_pkr"]:
                reasons.append("possible_duplicate_order")
        if a["email"] and a["email"] == b["email"]:
            reasons.append("same_email")

        similarity = _similarity(a["customer_name"], b["customer_name"])
        if (
            a["city"]
            and a["city"] == b["city"]
            and similarity >= FUZZY_NAME_THRESHOLD
        ):
            reasons.append("similar_name_same_city")

        if reasons:
            candidates.append(
                {
                    "source_row_a": a["source_row"],
                    "source_row_b": b["source_row"],
                    "match_reasons": ";".join(reasons),
                    "name_similarity": f"{similarity:.3f}",
                    "name_a": a["customer_name"],
                    "name_b": b["customer_name"],
                    "phone_a": a["phone"],
                    "phone_b": b["phone"],
                    "email_a": a["email"],
                    "email_b": b["email"],
                    "city_a": a["city"],
                    "city_b": b["city"],
                    "order_date_a": a["order_date"],
                    "order_date_b": b["order_date"],
                    "amount_pkr_a": a["amount_pkr"],
                    "amount_pkr_b": b["amount_pkr"],
                }
            )
    return candidates
