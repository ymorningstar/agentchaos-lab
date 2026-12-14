"""Pure pipelines used by the fault harness.

Each operation receives the accumulated context and returns one output. The
validators check arithmetic or shape, so injected corruption is detectable.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from agentchaos.faults import FaultProfile


@dataclass
class Operation:
    name: str
    fn: Callable[[dict], object]
    validate: Callable[[object], bool]
    max_attempts: int = 3

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not 1 <= len(self.name) <= 80:
            raise ValueError("operation name must be 1-80 characters")
        if not callable(self.fn) or not callable(self.validate):
            raise TypeError("fn and validate must be callable")
        if isinstance(self.max_attempts, bool) or not isinstance(self.max_attempts, int) or not 1 <= self.max_attempts <= 10:
            raise ValueError("max_attempts must be 1-10")


PROFILES = {
    "clean": FaultProfile(error_rate=0.0, timeout_rate=0.0, slow_rate=0.0, corrupt_rate=0.0),
    "resilient": FaultProfile(),
    "hostile": FaultProfile(error_rate=0.35, timeout_rate=0.15, slow_rate=0.30, corrupt_rate=0.25),
    "corruption": FaultProfile(error_rate=0.0, timeout_rate=0.0, slow_rate=0.10, corrupt_rate=0.60),
}


def _valid_invoice_invoice(value) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("lines"), list) and bool(value["lines"])
        and all(
            isinstance(line, dict)
            and isinstance(line.get("qty"), int) and line["qty"] > 0
            and isinstance(line.get("unit"), int) and line["unit"] > 0
            for line in value["lines"]
        )
    )


def _invoice_extract(context: dict):
    return {
        "invoice": "INV-1042",
        "lines": [
            {"sku": "A-1", "qty": 2, "unit": 500},
            {"sku": "B-2", "qty": 1, "unit": 250},
        ],
    }


def _invoice_total(context: dict):
    lines = context["extract"]["lines"]
    return {"total": sum(line["qty"] * line["unit"] for line in lines)}


def _valid_total(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("total"), int) and value["total"] > 0


def _invoice_tax(context: dict):
    total = context["total"]["total"]
    return {"tax": round(total * 0.14)}


def _valid_tax(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("tax"), int) and value["tax"] >= 0


def _invoice_finalize(context: dict):
    total = context["total"]["total"]
    tax = context["tax"]["tax"]
    return {"amount": total + tax, "currency": "USD", "total": total, "tax": tax}


def _valid_finalize(value) -> bool:
    if not isinstance(value, dict):
        return False
    total = value.get("total")
    tax = value.get("tax")
    amount = value.get("amount")
    return (
        isinstance(total, int) and total > 0
        and isinstance(tax, int) and tax >= 0
        and isinstance(amount, int)
        and amount == total + tax
        and value.get("currency") == "USD"
    )


def build_invoice() -> list[Operation]:
    return [
        Operation("extract", _invoice_extract, _valid_invoice_invoice),
        Operation("total", _invoice_total, _valid_total),
        Operation("tax", _invoice_tax, _valid_tax),
        Operation("finalize", _invoice_finalize, _valid_finalize),
    ]


def _search_fetch(context: dict):
    return {"docs": [
        {"id": "doc-3", "score": 0.91},
        {"id": "doc-1", "score": 0.77},
        {"id": "doc-2", "score": 0.64},
    ]}


def _valid_fetch(value) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("docs"), list) and len(value["docs"]) == 3
        and all(isinstance(doc.get("id"), str) and isinstance(doc.get("score"), float) for doc in value["docs"])
    )


def _search_rerank(context: dict):
    docs = context["fetch"]["docs"]
    ordered = sorted(docs, key=lambda doc: doc["score"], reverse=True)
    return {"ids": [doc["id"] for doc in ordered]}


def _valid_rerank(value) -> bool:
    return isinstance(value, dict) and value.get("ids") == ["doc-3", "doc-1", "doc-2"]


def _search_summarize(context: dict):
    ids = context["rerank"]["ids"]
    return {"text": "Top result: " + ids[0] + " (" + ", ".join(ids[1:]) + ")"}


def _valid_summary(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"].startswith("Top result: doc-3")


def build_search() -> list[Operation]:
    return [
        Operation("fetch", _search_fetch, _valid_fetch),
        Operation("rerank", _search_rerank, _valid_rerank),
        Operation("summarize", _search_summarize, _valid_summary),
    ]


def _report_load(context: dict):
    return {"rows": [
        {"sku": "A-1", "qty": 2, "price": 500},
        {"sku": "B-2", "qty": 1, "price": 250},
        {"sku": "C-3", "qty": 4, "price": 125},
    ]}


def _valid_rows(value) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("rows"), list)
        and len(value["rows"]) == 3
        and all(
            isinstance(row.get("sku"), str)
            and isinstance(row.get("qty"), int) and row["qty"] > 0
            and isinstance(row.get("price"), int) and row["price"] > 0
            for row in value["rows"]
        )
    )


def _report_aggregate(context: dict):
    rows = context["load"]["rows"]
    return {
        "count": sum(row["qty"] for row in rows),
        "total": sum(row["qty"] * row["price"] for row in rows),
    }


def _valid_aggregate(value) -> bool:
    return isinstance(value, dict) and value.get("count") == 7 and value.get("total") == 1750


def _report_render(context: dict):
    aggregate = context["aggregate"]
    return {"markdown": f"| items | total |\n| {aggregate['count']} | {aggregate['total']} |"}


def _valid_render(value) -> bool:
    return isinstance(value, dict) and isinstance(value.get("markdown"), str) and "| 7 | 1750 |" in value["markdown"]


def build_report() -> list[Operation]:
    return [
        Operation("load", _report_load, _valid_rows),
        Operation("aggregate", _report_aggregate, _valid_aggregate),
        Operation("render", _report_render, _valid_render),
    ]


SCENARIOS = {
    "invoice": build_invoice,
    "search": build_search,
    "report": build_report,
}
