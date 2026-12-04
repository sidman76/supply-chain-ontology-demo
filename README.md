# Supply Chain Ontology Demo: DTV, DP and CTX

An interactive web app built from `source/supply-chain-ontology-demo.html`. It shows how one Neo4j ontology
connects Design to Value (DTV), Digital Procurement (DP) and Cost to Serve (CTX), with Databricks metric
views supplying the governed numbers. All data is the sample potato-chip example.

## Run

```bash
uv sync
uv run uvicorn app.main:app --reload --port 8010
```

Open http://localhost:8010.

## What's in it

| Tab | What you can do |
|---|---|
| Overview | The three programs and the worked example. A **what-if simulator** lets you change the film or seasoning price, the freight rate and the cases per truck, and shows margin per case for each customer. |
| Graph explorer | The full sample graph (38 nodes, 57 relationships), coloured by program, with cross-program bridges as red dashed lines. You can click, drag, zoom, search and filter it, and open the original diagram. |
| Reasoning tests | Run Q1–Q9, the cross-domain multi-hop questions. Each run shows the result table, the path it lit up in the graph, and its Cypher. Q1 has a live price-change slider. |
| Agent scenarios | Step through or auto-play the nine agentic scenarios. Each step shows the agent, the tool it called and its query, and the graph lights up as the agents reach each node. The gaps the agent flags appear at the end. |
| Metric views | The Databricks metric views and their full SQL definitions. |
| ✦ Ask the agents | **Live agents.** Ask any question. An orchestrator agent on Claude plans the work and hands it to ontology, DTV, DP, CTX, value-ledger and data-quality agents. Every step, tool call and result streams into the page, and the graph lights up as the agents reach each node. |
| Build in Neo4j | The model and query scripts, with copy and download, plus a button that loads the sample data into Neo4j. |

## Live agents

Copy `.env.example` to `.env`, set `ANTHROPIC_API_KEY`, and restart the server.

- **Model**: `claude-opus-5-5` with adaptive thinking (summaries are shown in the trace). The orchestrator runs
  at effort `medium`, the ontology agent at `medium`, and the other specialists at `low`. Server-side refusal
  fallbacks (`fallbacks: "default"`) are on, so if the model declines a request, the API retries it on a
  fallback model.
- **Agents** (`app/agents/runtime.py`): each agent runs its own tool-use loop on the Messages API. The
  orchestrator's tools are the six `ask_*_agent` delegations plus `calculate`. It can call several agents in
  parallel, and each agent sees only the task text it is given.
- **Tools** (`app/agents/tools.py`), all read-only:
  - Graph: `resolve_entity`, `get_node`, `neighbors`, `find_paths`, `list_nodes`, plus `run_cypher` when Neo4j
    is connected. Write keywords are rejected, and queries run in a read transaction.
  - `query_metric_view`: the eight `edf_gold.*` views. Each agent may query only its own program's views.
  - `check_data_quality` and a safe `calculate`.
- **Metric views are simulated**: with no Databricks workspace connected, `query_metric_view` computes rows
  shaped like the views in `supply_chain_metric_views.sql` from the sample graph. To use real data, replace
  the view functions in `tools.py` with Databricks SQL calls (`SELECT … MEASURE(…)`).
- **Guardrails** (from the design doc): read-only tools; numbers must come from tools or `calculate`; answers
  show the path, the views used and the gaps found; mixed units are never added together. Each agent is
  limited to 14 model turns. Clicking **Stop**, or closing the page, cancels the run on the server.
- **Cost**: the page shows tokens and an estimated cost for each run. A typical question makes about 10–20
  API calls.

## Neo4j (optional)

Without Neo4j the app answers every test from a built-in offline engine (`app/graph.py`). That engine
mirrors the Cypher and gives the expected answers from the source document. To use a real database:

```bash
cp .env.example .env   # set NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD
```

Restart the server. On the **Build in Neo4j** tab, click **Load sample data into Neo4j**. The load uses
MERGE, so it's safe to re-run. Reasoning tests then run on Neo4j, and the badge reads "Ran on Neo4j".

## How it's built

- `scripts/extract.py` parses the source HTML into `app/data/`: the Cypher and SQL scripts, the diagram
  PNG, and `content.json` with the tables and scenarios. If the HTML changes, re-run
  `uv run python scripts/extract.py`.
- `app/graph.py` parses the graph from `supply_chain_ontology.cypher` (the single source of truth) and
  holds the offline engine for Q1–Q9.
- `app/main.py` is the FastAPI server: the JSON API, optional Neo4j and the static files.
- `app/static/` holds a plain HTML/CSS/JS front end. It has no build step and no CDN dependencies; the
  graph is drawn with a small SVG force layout.
