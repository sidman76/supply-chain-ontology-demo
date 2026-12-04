"""Tools the live agents can call.

Graph tools read the in-memory sample graph (or Neo4j, when it is connected).
Metric-view tools return rows shaped like the Databricks metric views in
supply_chain_metric_views.sql, computed from the sample data, because no
Databricks workspace is connected. Every tool is read-only.
"""

from __future__ import annotations

import ast
import json
import operator
import re
from collections import deque
from typing import Any, Callable

from ..graph import Graph, P

PERIOD = "FY26-P12"


# ---------------------------------------------------------------- graph tools
def _brief(n: dict) -> dict:
    return {"id": n["id"], "label": n["label"], "name": n["props"].get("name"), "program": n["group"]}


def resolve_entity(g: Graph, name: str, label: str | None = None) -> dict:
    q = name.lower().strip()
    hits = []
    for n in g.nodes.values():
        if label and n["label"].lower() != label.lower():
            continue
        hay = f"{n['id']} {n['props'].get('name', '')}".lower()
        score = 3 if q in (n["id"].lower(), str(n["props"].get("name", "")).lower()) else 2 if q in hay else \
            1 if all(w in hay for w in q.split()) else 0
        if score:
            hits.append((score, n))
    hits.sort(key=lambda x: -x[0])
    return {"query": name, "matches": [_brief(n) for _, n in hits[:8]]}


def get_node(g: Graph, node_id: str) -> dict:
    n = g.nodes.get(node_id)
    if not n:
        raise ValueError(f"No node with id {node_id!r}. Use resolve_entity to find ids.")
    return {**_brief(n), "properties": n["props"]}


def neighbors(g: Graph, node_id: str, rel_type: str | None = None, direction: str = "both") -> dict:
    if node_id not in g.nodes:
        raise ValueError(f"No node with id {node_id!r}.")
    out = []
    for e in g.edges:
        if rel_type and e["type"] != rel_type.upper():
            continue
        if direction in ("out", "both") and e["source"] == node_id:
            out.append({"direction": "out", "rel": e["type"], "rel_props": e["props"], "node": _brief(g.nodes[e["target"]])})
        if direction in ("in", "both") and e["target"] == node_id:
            out.append({"direction": "in", "rel": e["type"], "rel_props": e["props"], "node": _brief(g.nodes[e["source"]])})
    return {"node": _brief(g.nodes[node_id]), "relationships": out}


def find_paths(g: Graph, from_id: str, to_id: str, max_hops: int = 8, exclude_labels: list[str] | None = None) -> dict:
    """All shortest undirected paths between two nodes, with relationship directions shown."""
    for nid in (from_id, to_id):
        if nid not in g.nodes:
            raise ValueError(f"No node with id {nid!r}.")
    skip = set(exclude_labels or [])
    adj: dict[str, list[tuple[str, dict]]] = {}
    for e in g.edges:
        if {g.nodes[e["source"]]["label"], g.nodes[e["target"]]["label"]} & skip:
            continue
        adj.setdefault(e["source"], []).append((e["target"], e))
        adj.setdefault(e["target"], []).append((e["source"], e))
    best, paths, q = None, [], deque([(from_id, [from_id], [])])
    while q:
        cur, nodes, rels = q.popleft()
        if best is not None and len(rels) > best:
            break
        if cur == to_id:
            best = len(rels)
            paths.append((nodes, rels))
            continue
        if len(rels) >= max_hops:
            continue
        for nxt, e in adj.get(cur, []):
            if nxt not in nodes:
                q.append((nxt, nodes + [nxt], rels + [e]))
    rendered = []
    for nodes, rels in paths[:5]:
        s = nodes[0]
        for i, e in enumerate(rels):
            arrow = f"-[:{e['type']}]->" if e["source"] == nodes[i] else f"<-[:{e['type']}]-"
            s += f" {arrow} {nodes[i + 1]}"
        rendered.append({"hops": len(rels), "path": s, "node_ids": nodes,
                         "bridges": [e["bridge"] for e in rels if e.get("bridge")]})
    return {"from": from_id, "to": to_id, "paths": rendered or "No path found within max_hops."}


def list_nodes(g: Graph, label: str) -> dict:
    nodes = [n for n in g.nodes.values() if n["label"].lower() == label.lower()]
    if not nodes:
        labels = sorted({n["label"] for n in g.nodes.values()})
        raise ValueError(f"Unknown label {label!r}. Labels: {', '.join(labels)}")
    return {"label": nodes[0]["label"], "nodes": [{**_brief(n), "properties": n["props"]} for n in nodes]}


WRITE_RE = re.compile(r"\b(CREATE|MERGE|SET|DELETE|DETACH|REMOVE|DROP|LOAD\s+CSV|FOREACH)\b|CALL\s+(?!db\.schema)", re.I)


def run_cypher(driver, database: str | None, cypher: str) -> dict:
    if WRITE_RE.search(cypher):
        raise ValueError("Only read-only Cypher is allowed (MATCH / OPTIONAL MATCH / WITH / RETURN).")
    with driver.session(database=database) as s:
        rows = s.execute_read(lambda tx: [r.data() for r in tx.run(cypher)][:200])
    return {"rows": json.loads(json.dumps(rows, default=str)), "row_count": len(rows)}


# ------------------------------------------------- simulated metric views
def _customers(g: Graph):
    for e in g.edges:
        if e["type"] == "MEASURED_FOR":
            yield g.nodes[e["source"]], g.nodes[e["target"]]


def _rel(g: Graph, src: str | None = None, rtype: str | None = None, dst: str | None = None):
    return [e for e in g.edges if (src is None or e["source"] == src) and (rtype is None or e["type"] == rtype)
            and (dst is None or e["target"] == dst)]


def _one(g: Graph, src=None, rtype=None, dst=None, end="target"):
    es = _rel(g, src, rtype, dst)
    return g.nodes[es[0][end]] if es else None


def view_costed_bom(g: Graph) -> list[dict]:
    rows = []
    for bom in g.by_label("CostedBOM"):
        sku = _one(g, bom["id"], "COSTS")
        for c in _rel(g, bom["id"], "CONSUMES"):
            m = g.nodes[c["target"]]
            buy = _rel(g, None, "BUYS", m["id"])
            price = buy[0]["props"]["unit_price"] if buy else None
            rows.append({"sku_id": sku["id"], "bom_id": bom["id"], "fiscal_period": PERIOD, "material_id": m["id"],
                         "material_name": P(m, "name"), "material_type": P(m, "type"),
                         "qty_per_case": c["props"].get("qty_per_case"), "uom": c["props"].get("uom"),
                         "unit_cost_usd": price,
                         "material_cost_per_case_usd": round(c["props"]["qty_per_case"] * price, 4) if price else None,
                         "bom_cost_per_case_usd": P(bom, "cost_per_case"),
                         "note": None if price else "No purchase price linked for this material"})
    return rows


def view_initiative_value(g: Graph) -> list[dict]:
    rows = []
    for i in g.by_label("DTVInitiative"):
        for e in _rel(g, i["id"], "REDESIGNS"):
            p = g.nodes[e["target"]]
            pk = _one(g, p["id"], "PACKED_IN")
            before, after = P(pk, "cases_per_truck_before"), P(pk, "cases_per_truck_after")
            rows.append({"initiative_id": i["id"], "initiative_name": P(i, "name"), "status": P(i, "status"),
                         "sku_id": p["id"], "fiscal_period": PERIOD,
                         "mfg_cost_per_case_before_usd": P(p, "mfg_cost_per_case_before"),
                         "mfg_cost_per_case_after_usd": P(p, "mfg_cost_per_case_after"),
                         "mfg_saving_per_case_usd": P(i, "mfg_saving_per_case"),
                         "packaging_id": pk["id"] if pk else None,
                         "cases_per_truck_before": before, "cases_per_truck_after": after,
                         "truck_density_gain_pct": round((after / before - 1) * 100, 2) if before else None})
    return rows


def view_spend(g: Graph) -> list[dict]:
    rows = []
    for po in g.by_label("PurchaseOrder"):
        for b in _rel(g, po["id"], "BUYS"):
            m = g.nodes[b["target"]]
            sup, sc, k = _one(g, po["id"], "ISSUED_TO"), _one(g, po["id"], "CLASSIFIED_AS"), _one(g, po["id"], "GOVERNED_BY")
            rows.append({"po_id": po["id"], "supplier_id": sup and sup["id"], "supplier_name": P(sup, "name"),
                         "material_id": m["id"], "material_name": P(m, "name"), "spend_category": P(sc, "name"),
                         "contract_id": k and k["id"], "fiscal_period": PERIOD, "qty": P(po, "qty"), "uom": P(po, "uom"),
                         "avg_unit_price_usd": b["props"]["unit_price"],
                         "spend_usd": round(P(po, "qty") * b["props"]["unit_price"], 2),
                         "po_compliant": P(po, "compliant"), "on_contract": k is not None})
    return rows


def view_procurement_savings(g: Graph) -> list[dict]:
    rows = []
    for ps in g.by_label("ProcurementSaving"):
        k = _one(g, None, "DELIVERS", ps["id"], end="source")
        mats = sorted({g.nodes[b["target"]]["id"] for po in _rel(g, None, "GOVERNED_BY", k["id"])
                       for b in _rel(g, po["source"], "BUYS")}) if k else []
        rows.append({"saving_id": ps["id"], "contract_id": k and k["id"], "contract_name": P(k, "name"),
                     "saving_type": P(ps, "type"), "materials": mats, "savings_usd": P(ps, "amount_usd"),
                     "unit": "USD total"})
    return rows


def view_cost_to_serve(g: Graph) -> list[dict]:
    rows = []
    for cts, cu in _customers(g):
        sh = _one(g, None, "INCURS", cts["id"], end="source")
        sku = _one(g, sh["id"], "CARRIES") if sh else None
        loc = _one(g, sh["id"], "FROM_LOCATION") if sh else None
        bm = _one(g, cts["id"], "COMPARED_TO")
        total = P(cts, "total_per_case")
        rows.append({"customer_id": cu["id"], "customer_name": P(cu, "name"), "channel": P(cu, "channel"),
                     "sku_id": sku and sku["id"], "location_id": loc and loc["id"], "fiscal_period": PERIOD,
                     "cts_record_id": cts["id"],
                     **{f"{k}_per_case_usd": P(cts, k) for k in
                        ("freight", "warehousing", "delivery", "merchandising", "order_handling", "trade")},
                     "cts_per_case_usd": total, "cts_per_case_before_dtv_usd": P(cts, "total_per_case_before_dtv"),
                     "benchmark_id": bm and bm["id"], "benchmark_cts_per_case_usd": P(bm, "target_per_case"),
                     "cts_variance_vs_benchmark_usd": round(total - P(bm, "target_per_case"), 2) if bm else None})
    return rows


def view_shipment_freight(g: Graph) -> list[dict]:
    rows = []
    for sh in g.by_label("Shipment"):
        cu, k, cts, sku = _one(g, sh["id"], "DELIVERS_TO"), _one(g, None, "SETS_FREIGHT_RATE", sh["id"], end="source"), \
            _one(g, sh["id"], "INCURS"), _one(g, sh["id"], "CARRIES")
        pk = _one(g, sku["id"], "PACKED_IN") if sku else None
        rows.append({"shipment_id": sh["id"], "lane": P(sh, "lane"), "customer_id": cu and cu["id"],
                     "customer_name": P(cu, "name"), "sku_id": sku and sku["id"], "freight_contract_id": k and k["id"],
                     "fiscal_period": PERIOD, "drop_size_cases": P(sh, "drop_size_cases"),
                     "freight_per_truck_usd": P(k, "rate_per_truck"),
                     "cases_per_truck": P(pk, "cases_per_truck_after"),
                     "freight_per_case_usd": P(cts, "freight")})
    return rows


def view_sku_customer_economics(g: Graph) -> list[dict]:
    rows = []
    for r in view_cost_to_serve(g):
        sku = g.nodes.get(r["sku_id"])
        cu = g.nodes[r["customer_id"]]
        mfg = P(sku, "mfg_cost_per_case_after")
        price = P(cu, "net_price_per_case")
        margin = round(price - mfg - r["cts_per_case_usd"], 4)
        rows.append({"sku_id": r["sku_id"], "customer_id": r["customer_id"], "customer_name": r["customer_name"],
                     "channel": r["channel"], "fiscal_period": PERIOD, "net_price_per_case_usd": price,
                     "mfg_cost_per_case_usd": mfg, "cts_per_case_usd": r["cts_per_case_usd"],
                     "pocket_margin_per_case_usd": margin, "pocket_margin_pct": round(margin / price * 100, 2)})
    return rows


def view_value_ledger(g: Graph) -> list[dict]:
    rows, claims = [], {}
    mats_by_src: dict[str, list[str]] = {}
    for i in g.by_label("DTVInitiative"):
        mats_by_src[i["id"]] = [e["target"] for p in _rel(g, i["id"], "REDESIGNS") for e in _rel(g, p["target"], "MADE_FROM")]
    for r in view_procurement_savings(g):
        mats_by_src[r["saving_id"]] = r["materials"]
    for e in g.edges:
        if e["type"] not in ("REPORTS_VALUE", "REPORTS_SAVINGS"):
            continue
        prog = e["props"]["program"]
        for m in mats_by_src.get(e["source"], []):
            claims.setdefault(m, set()).add(prog)
    for e in g.edges:
        if e["type"] not in ("REPORTS_VALUE", "REPORTS_SAVINGS"):
            continue
        p = e["props"]
        mats = mats_by_src.get(e["source"], [])
        rows.append({"program": p["program"], "source_id": e["source"], "ledger_id": e["target"],
                     "amount_usd": p.get("amount_usd"), "amount_per_case_usd": p.get("amount_per_case"),
                     "unit": "USD total" if "amount_usd" in p else "USD per case",
                     "materials_affected": mats,
                     "programs_claiming_by_material": {m: sorted(claims.get(m, [])) for m in mats}})
    return rows


METRIC_VIEWS: dict[str, tuple[str, Callable[[Graph], list[dict]]]] = {
    "edf_gold.dtv.mv_costed_bom": ("DTV · BOM line: material cost per case and BOM cost per case", view_costed_bom),
    "edf_gold.dtv.mv_dtv_initiative_value": ("DTV · initiative × SKU: mfg saving per case, truck density", view_initiative_value),
    "edf_gold.dp.mv_spend": ("DP · PO line: supplier, material, contract, unit price, spend", view_spend),
    "edf_gold.dp.mv_procurement_savings": ("DP · saving record: contract, materials, savings USD", view_procurement_savings),
    "edf_gold.ctx.mv_cost_to_serve": ("CTX · SKU × customer: cost-to-serve components, benchmark variance", view_cost_to_serve),
    "edf_gold.ctx.mv_shipment_freight": ("CTX · shipment: freight per truck, cases per truck, freight per case", view_shipment_freight),
    "edf_gold.xdomain.mv_sku_customer_economics": ("Cross-domain · SKU × customer: price, mfg cost, CTS, pocket margin", view_sku_customer_economics),
    "edf_gold.xdomain.mv_value_ledger": ("Cross-domain · benefit claim: program, amount, unit, programs claiming each material", view_value_ledger),
}


def query_metric_view(g: Graph, view: str, filters: dict[str, Any] | None = None) -> dict:
    if view not in METRIC_VIEWS:
        raise ValueError(f"Unknown view {view!r}.")
    rows = METRIC_VIEWS[view][1](g)
    for k, v in (filters or {}).items():
        rows = [r for r in rows if k in r and str(r[k]).lower() == str(v).lower()]
    return {"view": view, "source": "sample data (simulated Databricks metric view)", "filters": filters or {},
            "row_count": len(rows), "rows": rows}


# ------------------------------------------------------- data quality checks
def check_data_quality(g: Graph, node_ids: list[str] | None = None) -> dict:
    scope = set(node_ids or g.nodes)
    issues = []
    for m in g.by_label("Material"):
        if m["id"] in scope and not _rel(g, m["id"], "SOURCED_FROM"):
            issues.append({"type": "missing_supplier_link", "node": m["id"],
                           "detail": f"{P(m, 'name')} has no SOURCED_FROM supplier."})
    for cts, cu in _customers(g):
        if cts["id"] not in scope and cu["id"] not in scope:
            continue
        if P(cts, "total_per_case_before_dtv") is None:
            issues.append({"type": "missing_baseline", "node": cts["id"],
                           "detail": f"{P(cu, 'name')} has no cost-to-serve figure from before DTV."})
        if not _rel(g, cts["id"], "COMPARED_TO"):
            issues.append({"type": "missing_benchmark", "node": cts["id"],
                           "detail": f"{P(cu, 'name')} has no cost-to-serve benchmark."})
        sh = _one(g, None, "INCURS", cts["id"], end="source")
        k = _one(g, None, "SETS_FREIGHT_RATE", sh["id"], end="source") if sh else None
        pk = _one(g, None, "SETS_CASES_PER_TRUCK", cts["id"], end="source")
        if k and pk:
            derived = round(P(k, "rate_per_truck") / P(pk, "cases_per_truck_after"), 2)
            if abs(derived - P(cts, "freight")) > 0.01:
                issues.append({"type": "stale_or_mismatched_figure", "node": cts["id"],
                               "detail": f"{P(cu, 'name')} records freight ${P(cts, 'freight')}/case, but contract "
                                         f"{k['id']} ${P(k, 'rate_per_truck')}/truck ÷ {P(pk, 'cases_per_truck_after')} "
                                         f"cases = ${derived}/case."})
    ledger = view_value_ledger(g)
    if len({r["unit"] for r in ledger}) > 1 and (scope & {r["source_id"] for r in ledger} or node_ids is None
                                                   or any(n["label"] == "ValueLedger" for n in map(g.nodes.get, scope) if n)):
        issues.append({"type": "mixed_units", "node": "LEDGER-FY26",
                       "detail": "Ledger mixes USD-per-case and USD-total claims; they cannot be added without volumes."})
    for r in ledger:
        for m, progs in r["programs_claiming_by_material"].items():
            if len(progs) > 1 and (m in scope or r["source_id"] in scope) and \
                    not any(i["type"] == "possible_double_count" and i["node"] == m for i in issues):
                issues.append({"type": "possible_double_count", "node": m,
                               "detail": f"{P(g.nodes[m], 'name')} benefit is claimed by {', '.join(progs)}."})
    return {"checked_nodes": len(scope), "issue_count": len(issues), "issues": issues}


# ---------------------------------------------------------------- calculate
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Mod: operator.mod}
_FUNCS = {"round": round, "abs": abs, "min": min, "max": max, "sum": lambda *a: sum(a)}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) <= 30:
        return [_eval(e) for e in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        return _FUNCS[node.func.id](*[_eval(a) for a in node.args])
    raise ValueError("Only numbers, + - * / ** %, parentheses and round/abs/min/max/sum are allowed.")


def calculate(expression: str) -> dict:
    if len(expression) > 300:
        raise ValueError("Expression too long.")
    value = _eval(ast.parse(expression, mode="eval"))
    r6 = lambda v: round(v, 6) if isinstance(v, float) else v  # noqa: E731
    return {"expression": expression, "result": [r6(v) for v in value] if isinstance(value, list) else r6(value)}
