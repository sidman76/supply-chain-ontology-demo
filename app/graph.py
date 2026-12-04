"""In-memory copy of the sample graph, parsed from supply_chain_ontology.cypher,
plus an offline engine that answers reasoning tests Q1-Q9 without Neo4j.

The engine mirrors the Cypher in supply_chain_reasoning_tests.cypher so the app
gives the same answers whether or not a Neo4j instance is connected.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent / "data"

GROUPS = {
    "Supplier": "core", "Material": "core", "Product": "core", "Location": "core", "Customer": "core",
    "DTVInitiative": "dtv", "ConsumerAttribute": "dtv", "Recipe": "dtv", "CostedBOM": "dtv", "PackagingSpec": "dtv",
    "PurchaseOrder": "dp", "Contract": "dp", "SpendCategory": "dp", "ProcurementSaving": "dp",
    "Shipment": "ctx", "CostToServe": "ctx", "Benchmark": "ctx", "CTXSaving": "ctx",
    "ValueLedger": "ledger",
    "ProductHierarchy": "ref", "UnitOfMeasure": "ref", "Currency": "ref", "FiscalPeriod": "ref",
}

NODE_RE = re.compile(r"^MERGE \((\w+):(\w+) \{id:'([^']*)'\}\)\s*(?:SET (.*))?$", re.S)
REL_RE = re.compile(r"^MERGE \((\w+)\)-\[(\w*):(\w+)\]->\((\w+)\)\s*(?:SET (.*))?$", re.S)
PROP_RE = re.compile(r"(\w+)\.(\w+)\s*=\s*('(?:[^'])*'|-?[\d.]+|true|false)")


def _value(raw: str) -> Any:
    if raw.startswith("'"):
        return raw[1:-1]
    if raw in ("true", "false"):
        return raw == "true"
    return float(raw) if "." in raw else int(raw)


def _props(set_clause: str | None) -> dict[str, Any]:
    return {k: _value(v) for _, k, v in PROP_RE.findall(set_clause or "")}


@dataclass
class Graph:
    nodes: dict[str, dict] = field(default_factory=dict)
    edges: list[dict] = field(default_factory=list)

    @classmethod
    def from_cypher(cls, path: Path = DATA / "supply_chain_ontology.cypher") -> "Graph":
        statements: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.lstrip().startswith("//"):
                continue
            if line.startswith("MERGE"):
                statements.append(line)
            elif statements and line[:1].isspace():
                statements[-1] += " " + line.strip()
        g, var_to_id = cls(), {}
        for st in statements:
            st = st.rstrip().rstrip(";")
            if m := NODE_RE.match(st):
                var, label, nid, sets = m.groups()
                var_to_id[var] = nid
                g.nodes[nid] = {"id": nid, "label": label, "group": GROUPS.get(label, "core"),
                                "props": {"id": nid, **_props(sets)}}
            elif m := REL_RE.match(st):
                a, _, rtype, b, sets = m.groups()
                props = _props(sets)
                g.edges.append({"id": f"e{len(g.edges)}", "source": var_to_id[a], "target": var_to_id[b],
                                "type": rtype, "props": props, "bridge": props.get("bridge")})
        return g

    # ---- traversal helpers -------------------------------------------------
    def out(self, nid: str, rtype: str) -> list[tuple[dict, dict]]:
        return [(e, self.nodes[e["target"]]) for e in self.edges if e["source"] == nid and e["type"] == rtype]

    def inn(self, nid: str, rtype: str) -> list[tuple[dict, dict]]:
        return [(e, self.nodes[e["source"]]) for e in self.edges if e["target"] == nid and e["type"] == rtype]

    def by_label(self, label: str) -> list[dict]:
        return [n for n in self.nodes.values() if n["label"] == label]

    def to_json(self) -> dict:
        return {"nodes": list(self.nodes.values()), "edges": self.edges}


def P(n: dict | None, key: str) -> Any:
    return None if n is None else n["props"].get(key)


def rnd(x: float | None, digits: int = 2) -> float | None:
    return None if x is None else round(x + 0.0, digits)


# ---- reasoning tests ------------------------------------------------------------
def q1(g: Graph, pct: float = 0.10):
    rows, hl = [], set()
    s = g.nodes["SUP-FILM-01"]
    for _, po in g.inn(s["id"], "ISSUED_TO"):
        for b, m in g.out(po["id"], "BUYS"):
            for c, bom in g.inn(m["id"], "CONSUMES"):
                for _, p in g.out(bom["id"], "COSTS"):
                    for _, sh in g.inn(p["id"], "CARRIES"):
                        for _, cts in g.out(sh["id"], "INCURS"):
                            for _, cu in g.out(cts["id"], "MEASURED_FOR"):
                                delta = c["props"]["qty_per_case"] * b["props"]["unit_price"] * pct
                                new_bom = P(bom, "cost_per_case") + delta
                                margin = P(cu, "net_price_per_case") - new_bom - P(cts, "total_per_case")
                                rows.append({"supplier": P(s, "name"), "material": P(m, "name"), "product": P(p, "name"),
                                             "bom_increase_per_case": rnd(delta, 4), "new_bom_cost_per_case": rnd(new_bom, 4),
                                             "customer": P(cu, "name"), "new_margin_per_case": rnd(margin, 4),
                                             "turns_negative": margin < 0})
                                hl |= {s["id"], po["id"], m["id"], bom["id"], p["id"], sh["id"], cts["id"], cu["id"]}
    return sorted(rows, key=lambda r: r["customer"]), hl


def q2(g: Graph):
    rows, hl = [], set()
    for i in g.by_label("DTVInitiative"):
        for _, pk in g.out(i["id"], "CHANGES"):
            if pk["label"] != "PackagingSpec":
                continue
            for _, cts in g.out(pk["id"], "SETS_CASES_PER_TRUCK"):
                for _, cu in g.out(cts["id"], "MEASURED_FOR"):
                    before, after = P(cts, "total_per_case_before_dtv"), P(cts, "total_per_case")
                    rows.append({"initiative": i["id"], "packaging": pk["id"], "customer": P(cu, "name"),
                                 "cts_before": before, "cts_after": after,
                                 "cts_reduction_per_case": None if before is None else rnd(before - after)})
                    hl |= {i["id"], pk["id"], cts["id"], cu["id"]}
    return sorted(rows, key=lambda r: r["customer"]), hl


def q3(g: Graph):
    rows, hl = [], set()
    for ca in g.by_label("ConsumerAttribute"):
        if P(ca, "importance") != "Low":
            continue
        for _, i in g.inn(ca["id"], "TESTED_AGAINST"):
            for _, p in g.out(i["id"], "REDESIGNS"):
                for _, m in g.out(p["id"], "MADE_FROM"):
                    if P(m, "type") != "Ingredient":
                        continue
                    for _, s in g.out(m["id"], "SOURCED_FROM"):
                        buys = g.inn(m["id"], "BUYS") or [(None, None)]
                        for b, po in buys:
                            scs = (g.out(po["id"], "CLASSIFIED_AS") if po else []) or [(None, None)]
                            for _, sc in scs:
                                rows.append({"attribute": P(ca, "name"), "decision": P(ca, "decision"), "initiative": i["id"],
                                             "material": P(m, "name"), "supplier": P(s, "name"), "spend_category": P(sc, "name"),
                                             "po": P(po, "id"), "unit_price": P(b, "unit_price")})
                                hl |= {x["id"] for x in (ca, i, p, m, s, po, sc) if x}
    return rows, hl


def q4(g: Graph):
    rows, hl = [], set()
    k = g.nodes["CON-FRT-2026"]
    for _, sh in g.out(k["id"], "SETS_FREIGHT_RATE"):
        for _, cts in g.out(sh["id"], "INCURS"):
            for _, cu in g.out(cts["id"], "MEASURED_FOR"):
                bm = next((n for _, n in g.out(cts["id"], "COMPARED_TO")), None)
                rows.append({"customer": P(cu, "name"), "cts_per_case": P(cts, "total_per_case"),
                             "target": P(bm, "target_per_case"), "has_benchmark": bm is not None,
                             "gap_per_case": None if bm is None else rnd(P(cts, "total_per_case") - P(bm, "target_per_case"))})
                hl |= {x["id"] for x in (k, sh, cts, cu, bm) if x}
    return sorted(rows, key=lambda r: r["customer"]), hl


def q5(g: Graph):
    rows, hl = [], set()
    for i in g.by_label("DTVInitiative"):
        for _, p in g.out(i["id"], "REDESIGNS"):
            for _, bom in g.inn(p["id"], "COSTS"):
                for _, m in g.out(bom["id"], "CONSUMES"):
                    for _, po in g.inn(m["id"], "BUYS"):
                        for _, k in g.out(po["id"], "GOVERNED_BY"):
                            for _, ps in g.out(k["id"], "DELIVERS"):
                                rows.append({"material": P(m, "name"), "dtv_initiative": i["id"], "dp_contract": k["id"],
                                             "dp_saving": ps["id"], "dp_saving_usd": P(ps, "amount_usd")})
                                hl |= {i["id"], p["id"], bom["id"], m["id"], po["id"], k["id"], ps["id"]}
    return rows, hl


def q6(g: Graph):
    rows, hl = [], set()
    for cts in g.by_label("CostToServe"):
        for _, bm in g.out(cts["id"], "COMPARED_TO"):
            if not P(cts, "total_per_case") > P(bm, "target_per_case"):
                continue
            for _, cu in g.out(cts["id"], "MEASURED_FOR"):
                for _, dc in g.inn(cu["id"], "SHIPS_TO"):
                    for _, plant in g.inn(dc["id"], "SHIPS_TO"):
                        if P(plant, "type") != "Plant":
                            continue
                        for _, p in g.inn(plant["id"], "PRODUCED_AT"):
                            for _, m in g.out(p["id"], "MADE_FROM"):
                                sups = g.out(m["id"], "SOURCED_FROM") or [(None, None)]
                                for _, s in sups:
                                    rows.append({"customer": P(cu, "name"), "dc": P(dc, "name"), "plant": P(plant, "name"),
                                                 "product": P(p, "name"), "material": P(m, "name"),
                                                 "supplier": P(s, "name") or "NO SUPPLIER LINKED"})
                                    hl |= {x["id"] for x in (cts, bm, cu, dc, plant, p, m, s) if x}
    return sorted(rows, key=lambda r: r["material"]), hl


def q7(g: Graph):
    groups: dict[tuple, dict] = {}
    hl = set()
    for ca in g.by_label("ConsumerAttribute"):
        if P(ca, "name") != "Bag looks full":
            continue
        for _, pk in g.out(ca["id"], "SHAPES"):
            for _, p in g.inn(pk["id"], "PACKED_IN"):
                for _, sh in g.inn(p["id"], "CARRIES"):
                    for _, cu in g.out(sh["id"], "DELIVERS_TO"):
                        before, after = P(pk, "cases_per_truck_before"), P(pk, "cases_per_truck_after")
                        key = (ca["id"], pk["id"])
                        row = groups.setdefault(key, {"attribute": P(ca, "name"), "packaging": pk["id"], "before": before,
                                                      "after": after, "pct_more_cases_per_truck": float(round((after / before - 1) * 100)),
                                                      "customers": []})
                        if P(cu, "name") not in row["customers"]:
                            row["customers"].append(P(cu, "name"))
                        hl |= {ca["id"], pk["id"], p["id"], sh["id"], cu["id"]}
    return list(groups.values()), hl


def q8(g: Graph):
    rows, hl = [], set()
    for k in g.by_label("Contract"):
        for _, sh in g.out(k["id"], "SETS_FREIGHT_RATE"):
            for _, cts in g.out(sh["id"], "INCURS"):
                for _, pk in g.inn(cts["id"], "SETS_CASES_PER_TRUCK"):
                    for _, cu in g.out(cts["id"], "MEASURED_FOR"):
                        derived = rnd(P(k, "rate_per_truck") / P(pk, "cases_per_truck_after"))
                        rows.append({"customer": P(cu, "name"), "rate_per_truck": P(k, "rate_per_truck"),
                                     "cases_per_truck": P(pk, "cases_per_truck_after"), "derived_freight_per_case": derived,
                                     "recorded_freight_per_case": P(cts, "freight"),
                                     "check": "MISMATCH" if abs(derived - P(cts, "freight")) > 0.01 else "OK"})
                        hl |= {k["id"], sh["id"], cts["id"], pk["id"], cu["id"]}
    return sorted(rows, key=lambda r: r["customer"]), hl


def _shortest_path(g: Graph, start: str, goal: str, max_hops: int = 8) -> list[str] | None:
    adj: dict[str, set[str]] = {}
    for e in g.edges:
        if "ValueLedger" in (g.nodes[e["source"]]["label"], g.nodes[e["target"]]["label"]):
            continue
        adj.setdefault(e["source"], set()).add(e["target"])
        adj.setdefault(e["target"], set()).add(e["source"])
    prev, q = {start: None}, deque([(start, 0)])
    while q:
        cur, d = q.popleft()
        if cur == goal:
            path = []
            while cur:
                path.append(cur)
                cur = prev[cur]
            return path[::-1]
        if d < max_hops:
            for nxt in sorted(adj.get(cur, ())):
                if nxt not in prev:
                    prev[nxt] = cur
                    q.append((nxt, d + 1))
    return None


def q9(g: Graph):
    rows, hl = [], set()
    for e in g.edges:
        if e["type"] not in ("REPORTS_VALUE", "REPORTS_SAVINGS"):
            continue
        path = _shortest_path(g, e["source"], "SKU-1OZ-64")
        if not path:
            continue
        rows.append({"program": e["props"].get("program"), "source": e["source"],
                     "amount_usd": e["props"].get("amount_usd"), "amount_per_case": e["props"].get("amount_per_case"),
                     "trace": [P(g.nodes[n], "name") or n for n in path], "hops": len(path) - 1})
        hl |= set(path)
    return sorted(rows, key=lambda r: r["program"]), hl


ENGINE = {"Q1": q1, "Q2": q2, "Q3": q3, "Q4": q4, "Q5": q5, "Q6": q6, "Q7": q7, "Q8": q8, "Q9": q9}


def split_tests(path: Path = DATA / "supply_chain_reasoning_tests.cypher") -> dict[str, str]:
    """Split the reasoning-tests file into {'Q1': '<cypher>', ...}."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^// (Q\d)\b", line):
            cur = m.group(1)
            out[cur] = [line]
        elif cur:
            out[cur].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}
