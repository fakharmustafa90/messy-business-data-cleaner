"""Duplicate *candidates* for human review, reported as groups.

Nothing here deletes or merges a row.  In sales data the same phone
number is often a genuine repeat customer, so repeat orders are one
``same_phone`` group -- never every pair of them (100 orders from one
customer used to mean 4,950 pair rows).  Stronger evidence gets its own
group: the same phone, date and amount (a possible double-entered
order), one email used with different phones, and very similar names in
the same city under different phones (connected groups, so those cannot
explode into pairs either).
"""

from __future__ import annotations

from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations

FUZZY_NAME_THRESHOLD = 0.88

DUPLICATE_HEADERS = [
    "candidate_type", "source_files", "source_rows", "source_references",
    "row_count", "match_reasons", "phones", "emails", "names", "cities",
    "order_dates", "amounts_pkr", "name_similarity",
]


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _unique(rows: list[dict[str, str]], field: str) -> str:
    return ";".join(sorted({r[field] for r in rows if r.get(field)}))


def _source_reference(row: dict[str, str]) -> str:
    source = row.get("source_file", "")
    return f"{source}:{row['source_row']}" if source else row["source_row"]


def _group(kind: str, rows: list[dict[str, str]], similarity: str = "") -> dict:
    rows = sorted(
        rows,
        key=lambda r: (int(r.get("_input_index", 0)), int(r["source_row"])),
    )
    source_files: list[str] = []
    for row in rows:
        source = row.get("source_file", "")
        if source and source not in source_files:
            source_files.append(source)
    return {
        "candidate_type": kind,
        "source_files": ";".join(source_files),
        "source_rows": ";".join(r["source_row"] for r in rows),
        "source_references": ";".join(_source_reference(r) for r in rows),
        "row_count": str(len(rows)),
        "match_reasons": kind,
        "phones": _unique(rows, "phone"),
        "emails": _unique(rows, "email"),
        "names": _unique(rows, "customer_name"),
        "cities": _unique(rows, "city"),
        "order_dates": _unique(rows, "order_date"),
        "amounts_pkr": _unique(rows, "amount_pkr"),
        "name_similarity": similarity,
    }


def find_duplicate_candidates(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Return one dict per duplicate-candidate *group* of clean rows."""
    candidates: list[dict[str, str]] = []

    by_phone: dict[str, list] = defaultdict(list)
    by_order: dict[tuple, list] = defaultdict(list)
    by_email: dict[str, list] = defaultdict(list)
    by_city: dict[str, list] = defaultdict(list)
    for row in rows:
        if row["phone"]:
            by_phone[row["phone"]].append(row)
            by_order[(row["phone"], row["order_date"], row["amount_pkr"])].append(row)
        if row["email"]:
            by_email[row["email"]].append(row)
        if row["city"]:
            by_city[row["city"]].append(row)

    for group in by_phone.values():
        if len(group) >= 2:
            candidates.append(_group("same_phone", group))
    for group in by_order.values():
        if len(group) >= 2:
            candidates.append(_group("possible_duplicate_order", group))
    for group in by_email.values():
        if len({r["phone"] for r in group}) >= 2:
            candidates.append(_group("same_email_different_phone", group))

    # Fuzzy identity: similar names, same city, different phones.
    # Connected groups, not pairs, so a common name cannot explode.
    for city_rows in by_city.values():
        parent = {id(r): id(r) for r in city_rows}
        by_id = {id(r): r for r in city_rows}
        edge_similarity: dict[int, list[float]] = defaultdict(list)

        def find(x, parent=parent):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        edges = []
        for a, b in combinations(city_rows, 2):
            if a["phone"] == b["phone"]:
                continue  # already one same_phone group
            similarity = _similarity(a["customer_name"], b["customer_name"])
            if similarity >= FUZZY_NAME_THRESHOLD:
                edges.append((a, b, similarity))
                parent[find(id(a))] = find(id(b))
        for a, b, similarity in edges:
            edge_similarity[find(id(a))].append(similarity)
        components: dict[int, list] = defaultdict(list)
        for row in city_rows:
            components[find(id(row))].append(row)
        for root, group in components.items():
            if len(group) >= 2 and root in edge_similarity:
                candidates.append(_group(
                    "similar_name_same_city", group,
                    similarity=f"{min(edge_similarity[root]):.3f}",
                ))

    order = {"same_phone": 0, "possible_duplicate_order": 1,
             "same_email_different_phone": 2, "similar_name_same_city": 3}
    return sorted(
        candidates,
        key=lambda c: (
            order[c["candidate_type"]],
            c["source_references"].split(";")[0],
        ),
    )
