"""Live multi-agent runtime on the Claude Messages API.

An orchestrator agent plans the work and delegates to specialist agents
(ontology, DTV, DP, CTX, value ledger, data quality). Each specialist is its own
tool-use loop with only the tools its role needs. Every model turn, tool call and
tool result is emitted as an event so the web UI can show the run as it happens.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import anthropic

from ..graph import Graph
from . import tools as T

MODEL = "claude-opus-5-5"
MAX_TURNS = 14          # model turns per agent before it must stop
MAX_RESULT_CHARS = 24_000
PRICE_IN, PRICE_OUT = 4.00, 20.00  # USD per million tokens, claude-opus-5-5

Emit = Callable[[dict], Awaitable[None]]


# ----------------------------------------------------------------- prompts
def schema_summary(g: Graph) -> str:
    patterns = sorted({f"(:{g.nodes[e['source']]['label']})-[:{e['type']}]->(:{g.nodes[e['target']]['label']})"
                       + (f"  # bridge {e['bridge']}" if e.get("bridge") else "") for e in g.edges})
    groups: dict[str, list[str]] = {}
    for n in g.nodes.values():
        groups.setdefault(n["group"], [])
        if n["label"] not in groups[n["group"]]:
            groups[n["group"]].append(n["label"])
    labels = "\n".join(f"- {k}: {', '.join(v)}" for k, v in groups.items())
    return f"Node labels by area:\n{labels}\n\nRelationship patterns:\n" + "\n".join(patterns)


GUARDRAILS = """Rules:
- You are read-only. Never claim to have changed data.
- Every number in your answer must come from a tool result or from the calculate tool. Never estimate.
- Use node ids exactly as tools return them.
- If data is missing, inconsistent or ambiguous, say so plainly instead of guessing.
- Never add figures that are in different units (for example USD per case and USD total)."""

ORCHESTRATOR = """You are the orchestrator for a supply chain analytics team. Three programs share one ontology:
DTV (Design to Value: product and packaging design, costed BOM), DP (Digital Procurement: POs, contracts,
savings) and CTX (Cost to Serve: shipments, cost per case, benchmarks). A Value & Savings Ledger collects
each program's claimed benefit. The data is an illustrative sample (one chip SKU, two customers).

Answer the user's question by delegating to specialist agents. Each one only knows what you put in its task,
so give it the entity ids, names and figures it needs.
- ask_ontology_agent: resolve names to node ids and find how entities connect across programs (paths).
- ask_dtv_agent / ask_dp_agent / ask_ctx_agent: governed figures from that program's metric views.
- ask_value_ledger_agent: benefits each program reports and overlaps between them.
- ask_data_quality_agent: check the entities on your path for missing links, baselines, benchmarks,
  stale figures, double counting and mixed units. Run this before answering any question about figures.
Call independent agents in parallel. Use calculate for arithmetic. Keep the plan short.

Final answer, in Markdown:
1. A direct answer in two or three sentences.
2. **Path**: the graph path the answer follows, as node ids with arrows.
3. **Numbers**: each figure with the metric view it came from.
4. **Gaps flagged**: what data was missing or inconsistent, or "None".

{guardrails}

Ontology schema:
{schema}"""

SPECIALISTS: dict[str, dict[str, Any]] = {
    "ontology": {
        "name": "Ontology agent",
        "effort": "medium",
        "tools": ["resolve_entity", "get_node", "neighbors", "find_paths", "list_nodes"],
        "system": """You are the ontology agent. You walk the supply chain knowledge graph to resolve names to node ids
and find how entities connect across DTV, DP and CTX. Prefer find_paths and neighbors over guessing structure.
Report the ids you found, the paths (with relationship types and directions) and any relevant node properties.
Be concise.

{guardrails}

Ontology schema:
{schema}""",
    },
    "dtv": {
        "name": "DTV agent", "effort": "low",
        "tools": ["query_metric_view", "calculate"],
        "views": ["edf_gold.dtv.mv_costed_bom", "edf_gold.dtv.mv_dtv_initiative_value",
                  "edf_gold.xdomain.mv_sku_customer_economics"],
        "system": """You are the DTV (Design to Value) agent. You read DTV metric views: costed BOM, material cost per case,
initiative value and truck density. Query the views, then report the figures asked for with the view each came from.
Be concise.

{guardrails}

Views you can query:
{views}""",
    },
    "dp": {
        "name": "DP agent", "effort": "low",
        "tools": ["query_metric_view", "calculate"],
        "views": ["edf_gold.dp.mv_spend", "edf_gold.dp.mv_procurement_savings"],
        "system": """You are the DP (Digital Procurement) agent. You read DP metric views: spend, unit price, contract
coverage and procurement savings. Report the figures asked for with the view each came from. Be concise.

{guardrails}

Views you can query:
{views}""",
    },
    "ctx": {
        "name": "CTX agent", "effort": "low",
        "tools": ["query_metric_view", "calculate"],
        "views": ["edf_gold.ctx.mv_cost_to_serve", "edf_gold.ctx.mv_shipment_freight",
                  "edf_gold.xdomain.mv_sku_customer_economics"],
        "system": """You are the CTX (Cost to Serve) agent. You read CTX metric views: cost to serve by component, benchmarks,
freight efficiency and margin by customer. Report the figures asked for with the view each came from. Be concise.

{guardrails}

Views you can query:
{views}""",
    },
    "ledger": {
        "name": "Value ledger agent", "effort": "low",
        "tools": ["query_metric_view", "find_paths", "calculate"],
        "views": ["edf_gold.xdomain.mv_value_ledger", "edf_gold.dp.mv_procurement_savings",
                  "edf_gold.dtv.mv_dtv_initiative_value"],
        "system": """You are the value ledger agent. You reconcile the benefits each program reports into the Value & Savings
Ledger, trace each claim to what it affects (find_paths, excluding the ValueLedger label), and check for double
counting and mixed units. Report each claim with its unit and the view it came from. Be concise.

{guardrails}

Views you can query:
{views}""",
    },
    "dq": {
        "name": "Data quality agent", "effort": "low",
        "tools": ["check_data_quality", "get_node", "neighbors"],
        "system": """You are the data quality agent. Given entities on an analysis path, run check_data_quality on their node
ids (include the customers, cost-to-serve records, materials and ledger sources involved) and report each issue
that matters for the question, in one line each. If there are none, say so. Do not speculate beyond the checks.

{guardrails}""",
    },
}

DELEGATES = {
    "ask_ontology_agent": "ontology", "ask_dtv_agent": "dtv", "ask_dp_agent": "dp",
    "ask_ctx_agent": "ctx", "ask_value_ledger_agent": "ledger", "ask_data_quality_agent": "dq",
}


# ------------------------------------------------------------ tool schemas
def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


def tool_defs(views: list[str] | None = None, cypher: bool = False) -> dict[str, dict]:
    defs = {
        "resolve_entity": {
            "description": "Find graph nodes whose id or name matches a name, e.g. 'Sample Film Co.' or 'club'. "
                           "Optionally restrict to one node label.",
            "input_schema": _schema({"name": {"type": "string"},
                                     "label": {"type": "string", "description": "Optional node label, e.g. Supplier"}},
                                    ["name"])},
        "get_node": {
            "description": "Get one node's label and all its properties by id.",
            "input_schema": _schema({"node_id": {"type": "string"}}, ["node_id"])},
        "neighbors": {
            "description": "List a node's relationships and the nodes on the other end, with relationship properties.",
            "input_schema": _schema({"node_id": {"type": "string"},
                                     "rel_type": {"type": "string", "description": "Optional relationship type filter"},
                                     "direction": {"type": "string", "enum": ["in", "out", "both"]}}, ["node_id"])},
        "find_paths": {
            "description": "Shortest paths (ignoring direction, max 8 hops) between two node ids, rendered with "
                           "relationship types and directions, plus any cross-program bridges on the way.",
            "input_schema": _schema({"from_id": {"type": "string"}, "to_id": {"type": "string"},
                                     "max_hops": {"type": "integer", "minimum": 1, "maximum": 8},
                                     "exclude_labels": {"type": "array", "items": {"type": "string"},
                                                        "description": "Labels to route around, e.g. ['ValueLedger']"}},
                                    ["from_id", "to_id"])},
        "list_nodes": {
            "description": "List every node with a given label and its properties.",
            "input_schema": _schema({"label": {"type": "string"}}, ["label"])},
        "check_data_quality": {
            "description": "Check nodes for missing supplier links, missing pre-DTV baselines, missing benchmarks, "
                           "freight that disagrees with contract rate ÷ cases per truck, double-counted benefits and "
                           "mixed ledger units. Pass the node ids on the analysis path; omit to check the whole graph.",
            "input_schema": _schema({"node_ids": {"type": "array", "items": {"type": "string"}}}, [])},
        "calculate": {
            "description": "Evaluate an arithmetic expression exactly, e.g. 'round(0.25*2.10*0.10, 4)'. "
                           "Supports + - * / ** %, parentheses, round, abs, min, max, sum. To compute several values in one "
                           "call, pass a list: '[0.25*2.1*0.1, 14-9.4-3.35]'.",
            "input_schema": _schema({"expression": {"type": "string"}}, ["expression"])},
    }
    if views:
        catalog = "; ".join(f"{v}: {T.METRIC_VIEWS[v][0]}" for v in views)
        defs["query_metric_view"] = {
            "description": "Query a governed metric view. Returns rows with every dimension and measure, filtered "
                           f"by exact match on any column. Views: {catalog}",
            "input_schema": _schema({"view": {"type": "string", "enum": views},
                                     "filters": {"type": "object", "description": "Column → value, e.g. {\"sku_id\": \"SKU-1OZ-64\"}",
                                                 "additionalProperties": {"type": ["string", "number", "boolean"]}}},
                                    ["view"])}
    if cypher:
        defs["run_cypher"] = {
            "description": "Run a read-only Cypher query (MATCH / OPTIONAL MATCH / WITH / RETURN) on the live Neo4j "
                           "database, which holds the same graph. Returns up to 200 rows.",
            "input_schema": _schema({"cypher": {"type": "string"}}, ["cypher"])}
    return defs


def delegate_defs() -> dict[str, dict]:
    desc = {
        "ask_ontology_agent": "Resolve names to node ids and find cross-program paths in the graph.",
        "ask_dtv_agent": "Get DTV figures: costed BOM, material cost per case, initiative value, truck density.",
        "ask_dp_agent": "Get DP figures: spend, unit prices, contracts, procurement savings.",
        "ask_ctx_agent": "Get CTX figures: cost to serve by customer, benchmarks, freight, margin per case.",
        "ask_value_ledger_agent": "Reconcile ledger benefits by program, trace them, check double counting and units.",
        "ask_data_quality_agent": "Check entities on the path for gaps and inconsistencies before answering.",
    }
    return {k: {"description": v + " The agent sees only the task text you send.",
                "input_schema": _schema({"task": {"type": "string",
                                                  "description": "What to find, with the ids and context it needs"}},
                                        ["task"])} for k, v in desc.items()}


# ------------------------------------------------------------------ runtime
@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0
    calls: int = 0

    def add(self, u) -> None:
        self.input += u.input_tokens or 0
        self.output += u.output_tokens or 0
        self.cache_read += getattr(u, "cache_read_input_tokens", 0) or 0
        self.cache_write += getattr(u, "cache_creation_input_tokens", 0) or 0
        self.calls += 1

    def cost(self) -> float:
        billed_in = self.input + self.cache_write * 1.25 + self.cache_read * 0.1
        return round(billed_in / 1e6 * PRICE_IN + self.output / 1e6 * PRICE_OUT, 4)


@dataclass
class AgentRun:
    graph: Graph
    emit: Emit
    client: anthropic.AsyncAnthropic
    neo4j_driver: Any = None
    neo4j_db: str | None = None
    usage: Usage = field(default_factory=Usage)
    _seq: int = 0

    def __post_init__(self) -> None:
        ids = sorted(self.graph.nodes, key=len, reverse=True)
        self._id_re = re.compile("|".join(re.escape(i) for i in ids))
        self._schema = schema_summary(self.graph)

    def _ids_in(self, text: str) -> list[str]:
        return sorted(set(self._id_re.findall(text)))

    async def _send(self, event: dict) -> None:
        self._seq += 1
        await self.emit({"seq": self._seq, "t": round(time.time(), 3), **event})

    # ---- public entry point
    async def run(self, question: str) -> str:
        await self._send({"type": "run_start", "question": question, "model": MODEL,
                          "graph_source": "neo4j" if self.neo4j_driver else "offline"})
        try:
            answer = await self._loop("orchestrator", "Orchestrator", question, depth=0, parent=None)
            await self._send({"type": "answer", "text": answer, "highlight": self._ids_in(answer)})
            return answer
        finally:
            await self._send({"type": "usage", "input_tokens": self.usage.input, "output_tokens": self.usage.output,
                              "cache_read_tokens": self.usage.cache_read, "cache_write_tokens": self.usage.cache_write, "api_calls": self.usage.calls,
                              "est_cost_usd": self.usage.cost()})

    # ---- one agent's tool-use loop
    def _config(self, key: str) -> tuple[str, dict[str, dict], str]:
        if key == "orchestrator":
            defs = {**delegate_defs(), "calculate": tool_defs()["calculate"]}
            return ORCHESTRATOR.format(guardrails=GUARDRAILS, schema=self._schema), defs, "medium"
        spec = SPECIALISTS[key]
        all_defs = tool_defs(spec.get("views"), cypher=bool(self.neo4j_driver) and key == "ontology")
        names = spec["tools"] + (["run_cypher"] if "run_cypher" in all_defs else [])
        views = "\n".join(f"- {v}: {T.METRIC_VIEWS[v][0]}" for v in spec.get("views", []))
        system = spec["system"].format(guardrails=GUARDRAILS, schema=self._schema, views=views)
        return system, {n: all_defs[n] for n in names}, spec["effort"]

    async def _loop(self, key: str, agent: str, task: str, depth: int, parent: str | None) -> str:
        self._runs = getattr(self, "_runs", 0) + 1
        run = f"r{self._runs}"
        system, defs, effort = self._config(key)
        tools = [{"name": n, **d} for n, d in defs.items()]
        messages: list[dict] = [{"role": "user", "content": task}]
        await self._send({"type": "agent_start", "agent": agent, "key": key, "depth": depth, "task": task,
                          "run": run, "parent": parent})
        final = ""
        for _ in range(MAX_TURNS):
            resp = await self.client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=system,
                tools=tools,
                messages=messages,
                thinking={"type": "adaptive", "display": "summarized"},
                output_config={"effort": effort},
                cache_control={"type": "ephemeral"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
            self.usage.add(resp.usage)
            if resp.stop_reason == "refusal":
                final = "The model declined this request."
                await self._send({"type": "error", "agent": agent, "run": run, "message": final})
                break
            for b in resp.content:
                if b.type == "thinking" and b.thinking:
                    await self._send({"type": "thinking", "agent": agent, "run": run, "depth": depth, "text": b.thinking})
                elif b.type == "text" and b.text.strip():
                    final = b.text
                    if resp.stop_reason == "tool_use":
                        await self._send({"type": "text", "agent": agent, "run": run, "depth": depth, "text": b.text})
            messages.append({"role": "assistant", "content": resp.content})
            if resp.stop_reason == "pause_turn":
                continue
            uses = [b for b in resp.content if b.type == "tool_use"]
            if resp.stop_reason != "tool_use" or not uses:
                break
            results = await asyncio.gather(*(self._exec(agent, key, run, depth, u) for u in uses))
            messages.append({"role": "user", "content": list(results)})
        else:
            final = final or "Stopped: this agent reached its step limit before finishing."
        await self._send({"type": "agent_end", "agent": agent, "run": run, "depth": depth, "result": final,
                          "highlight": self._ids_in(final)})
        return final

    # ---- tool execution
    async def _exec(self, agent: str, key: str, run: str, depth: int, use) -> dict:
        args = use.input if isinstance(use.input, dict) else {}
        call_id = use.id
        await self._send({"type": "tool_call", "agent": agent, "run": run, "depth": depth, "id": call_id,
                          "tool": use.name, "input": args})
        started = time.time()
        is_error = False
        try:
            if use.name in DELEGATES and key == "orchestrator":
                task = str(args.get("task", "")).strip()
                if not task:
                    raise ValueError("task is required")
                sub = DELEGATES[use.name]
                content = await self._loop(sub, SPECIALISTS[sub]["name"], task, depth + 1, parent=call_id)
            else:
                allowed = SPECIALISTS.get(key, {}).get("views")
                if use.name == "query_metric_view" and allowed is not None and args.get("view") not in allowed:
                    raise ValueError(f"This agent can only query: {', '.join(allowed)}")
                out = await asyncio.to_thread(self._run_tool, use.name, args)
                content = json.dumps(out, default=str)
        except Exception as exc:  # noqa: BLE001 - every tool error goes back to the model
            is_error, content = True, f"Error: {exc}"
        if len(content) > MAX_RESULT_CHARS:
            content = content[:MAX_RESULT_CHARS] + "\n…(truncated)"
        await self._send({"type": "tool_result", "agent": agent, "run": run, "depth": depth, "id": call_id, "tool": use.name,
                          "is_error": is_error, "ms": int((time.time() - started) * 1000),
                          "output": content, "highlight": self._ids_in(content)})
        return {"type": "tool_result", "tool_use_id": call_id, "content": content, "is_error": is_error}

    def _run_tool(self, name: str, a: dict) -> Any:
        g = self.graph
        if name == "resolve_entity":
            return T.resolve_entity(g, a["name"], a.get("label"))
        if name == "get_node":
            return T.get_node(g, a["node_id"])
        if name == "neighbors":
            return T.neighbors(g, a["node_id"], a.get("rel_type"), a.get("direction") or "both")
        if name == "find_paths":
            return T.find_paths(g, a["from_id"], a["to_id"], int(a.get("max_hops") or 8), a.get("exclude_labels"))
        if name == "list_nodes":
            return T.list_nodes(g, a["label"])
        if name == "query_metric_view":
            return T.query_metric_view(g, a["view"], a.get("filters"))
        if name == "check_data_quality":
            return T.check_data_quality(g, a.get("node_ids"))
        if name == "calculate":
            return T.calculate(a["expression"])
        if name == "run_cypher" and self.neo4j_driver:
            return T.run_cypher(self.neo4j_driver, self.neo4j_db, a["cypher"])
        raise ValueError(f"Unknown tool {name}")
