"""FastAPI server for the Supply Chain Ontology demo.

Run:  uv run uvicorn app.main:app --reload --port 8000

Neo4j is optional. Set NEO4J_URI, NEO4J_USER and NEO4J_PASSWORD (in the shell or
in a .env file at the project root) to run the reasoning tests against a real
database; without them the app answers from its built-in offline engine.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import asyncio

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles

from .graph import DATA, ENGINE, Graph, split_tests

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADS = {
    "supply_chain_ontology.cypher", "supply_chain_queries.cypher",
    "supply_chain_reasoning_tests.cypher", "supply_chain_metric_views.sql", "ontology.png",
}


def _load_env() -> None:
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
GRAPH = Graph.from_cypher()
CONTENT = json.loads((DATA / "content.json").read_text(encoding="utf-8"))
TESTS = split_tests()

app = FastAPI(title="Supply Chain Ontology Demo")


# ---- Neo4j (optional) -----------------------------------------------------------
_driver = None


def neo4j_driver():
    global _driver
    uri = os.environ.get("NEO4J_URI")
    if not uri:
        return None
    if _driver is None:
        from neo4j import GraphDatabase

        _driver = GraphDatabase.driver(
            uri, auth=(os.environ.get("NEO4J_USER", "neo4j"), os.environ.get("NEO4J_PASSWORD", "")))
    return _driver


def _db() -> str | None:
    return os.environ.get("NEO4J_DATABASE") or None


def _plain(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


@app.get("/api/neo4j/status")
def neo4j_status():
    drv = neo4j_driver()
    if drv is None:
        return {"configured": False, "connected": False,
                "message": "Neo4j not configured. Using the built-in offline engine."}
    try:
        drv.verify_connectivity()
        with drv.session(database=_db()) as s:
            nodes = s.run("MATCH (n) RETURN count(n) AS c").single()["c"]
        return {"configured": True, "connected": True, "uri": os.environ["NEO4J_URI"], "node_count": nodes,
                "message": f"Connected to {os.environ['NEO4J_URI']} ({nodes} nodes)."}
    except Exception as exc:  # noqa: BLE001 - report any driver error to the UI
        return {"configured": True, "connected": False, "uri": os.environ["NEO4J_URI"],
                "message": f"Could not connect: {exc}"}


@app.post("/api/neo4j/seed")
def neo4j_seed():
    """Load the model and sample data into Neo4j. It uses MERGE, so re-running is safe."""
    drv = neo4j_driver()
    if drv is None:
        raise HTTPException(400, "Neo4j is not configured (set NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD).")
    script = (DATA / "supply_chain_ontology.cypher").read_text(encoding="utf-8")
    script = "\n".join(l for l in script.splitlines() if not l.lstrip().startswith("//"))
    statements = [s.strip() for s in re.split(r";\s*\n", script) if s.strip()]
    with drv.session(database=_db()) as s:
        for st in statements:
            s.run(st.rstrip(";")).consume()
        nodes = s.run("MATCH (n) RETURN count(n) AS c").single()["c"]
    return {"statements": len(statements), "node_count": nodes}


# ---- API ----------------------------------------------------------------------
@app.get("/api/content")
def content():
    return CONTENT


@app.get("/api/graph")
def graph():
    return GRAPH.to_json()


@app.get("/api/tests")
def tests():
    return [{**row, "id": row["#"], "cypher": TESTS.get(row["#"], "")} for row in CONTENT["reasoning_tests"]]


@app.post("/api/tests/{qid}/run")
def run_test(qid: str, mode: str = Query("auto", pattern="^(auto|offline|neo4j)$"),
             pct: float = Query(10.0, ge=-100, le=500)):
    qid = qid.upper()
    if qid not in ENGINE:
        raise HTTPException(404, f"Unknown test {qid}")
    cypher = TESTS[qid]
    kwargs = {"pct": pct / 100} if qid == "Q1" else {}
    rows, highlight = ENGINE[qid](GRAPH, **kwargs)
    used, note = "offline", None

    drv = neo4j_driver() if mode in ("auto", "neo4j") else None
    if drv is not None:
        try:
            query = "\n".join(l for l in cypher.splitlines() if not l.lstrip().startswith("//")).rstrip().rstrip(";")
            params = {}
            if qid == "Q1":
                query = query.replace("* 0.10 AS delta", "* $pct AS delta")
                params["pct"] = pct / 100
            with drv.session(database=_db()) as s:
                rows = [_plain(r.data()) for r in s.execute_read(lambda tx: list(tx.run(query, params)))]
            used = "neo4j"
        except Exception as exc:  # noqa: BLE001
            if mode == "neo4j":
                raise HTTPException(502, f"Neo4j query failed: {exc}") from exc
            note = f"Neo4j query failed, showing offline result: {exc}"
    elif mode == "neo4j":
        raise HTTPException(400, "Neo4j is not configured.")

    columns = list(rows[0].keys()) if rows else []
    return {"id": qid, "mode": used, "note": note, "columns": columns, "rows": rows,
            "highlight": sorted(highlight), "cypher": cypher}


# ---- Live agents ------------------------------------------------------------------
def _anthropic_configured() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


@app.get("/api/agents/status")
def agents_status():
    from .agents.runtime import MODEL

    ok = _anthropic_configured()
    return {"configured": ok, "model": MODEL,
            "message": f"Agents run on {MODEL}." if ok else
            "No Claude API key found. Add ANTHROPIC_API_KEY to the .env file in the project folder and restart the server."}


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


@app.post("/api/agents/run")
async def agents_run(body: AskBody, request: Request):
    """Run the agent team on a question and stream every step as Server-Sent Events."""
    if not _anthropic_configured():
        raise HTTPException(400, agents_status()["message"])
    import anthropic

    from .agents.runtime import AgentRun

    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: dict) -> None:
        await queue.put(event)

    drv = neo4j_driver()
    if drv is not None:
        try:
            await asyncio.to_thread(drv.verify_connectivity)
        except Exception:  # noqa: BLE001 - fall back to the in-memory graph
            drv = None
    runner = AgentRun(GRAPH, emit, anthropic.AsyncAnthropic(), neo4j_driver=drv, neo4j_db=_db())

    async def job():
        try:
            await runner.run(body.question)
        except anthropic.AuthenticationError:
            await emit({"type": "error", "message": "The Claude API key was rejected. Check ANTHROPIC_API_KEY in .env."})
        except anthropic.RateLimitError:
            await emit({"type": "error", "message": "Rate limited by the Claude API. Wait a moment and try again."})
        except anthropic.APIStatusError as exc:
            await emit({"type": "error", "message": f"Claude API error {exc.status_code}: {exc.message}"})
        except anthropic.APIConnectionError:
            await emit({"type": "error", "message": "Could not reach the Claude API. Check the network connection."})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await emit({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            await queue.put({"type": "done"})

    task = asyncio.create_task(job())

    async def stream():
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(event, default=str)}\n\n"
                if event["type"] == "done":
                    break
        finally:
            task.cancel()  # the browser stopped or left: stop spending tokens

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/files/{name}")
def download(name: str):
    if name not in DOWNLOADS:
        raise HTTPException(404)
    return FileResponse(DATA / name, filename=name)


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
