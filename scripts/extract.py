"""Extract the demo content from the source HTML into data files the web app serves.

Usage:  uv run python scripts/extract.py [path/to/source.html]

Writes into app/data/:
  supply_chain_ontology.cypher         model + sample data   (pre#src-model)
  supply_chain_queries.cypher          exploration queries   (pre#src-explore)
  supply_chain_reasoning_tests.cypher  reasoning tests Q1-Q9 (pre#src-tests)
  supply_chain_metric_views.sql        Databricks views      (pre#src-sql)
  ontology.png                         the original ontology diagram
  content.json                         tables, scenarios and other structured text
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup, Tag

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "source" / "supply-chain-ontology-demo.html"
OUT = ROOT / "app" / "data"

CODE_BLOCKS = {
    "src-model": "supply_chain_ontology.cypher",
    "src-explore": "supply_chain_queries.cypher",
    "src-tests": "supply_chain_reasoning_tests.cypher",
    "src-sql": "supply_chain_metric_views.sql",
}


def text(el: Tag | None) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def table_rows(tbl: Tag) -> list[dict[str, str]]:
    heads = [text(th) or f"col{i}" for i, th in enumerate(tbl.select("thead th"))]
    rows = []
    for tr in tbl.select("tbody tr"):
        cells = [text(td) for td in tr.find_all("td")]
        rows.append(dict(zip(heads, cells)))
    return rows


def table_after(h: Tag) -> Tag:
    tbl = h.find_next("table")
    assert tbl is not None, f"no table after {h}"
    return tbl


def heading(soup: BeautifulSoup, name: str, tag: str = "h3") -> Tag:
    for h in soup.find_all(tag):
        if text(h) == name:
            return h
    raise KeyError(name)


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC
    soup = BeautifulSoup(src.read_text(encoding="utf-8"), "html.parser")
    OUT.mkdir(parents=True, exist_ok=True)

    for pre_id, name in CODE_BLOCKS.items():
        pre = soup.find("pre", id=pre_id)
        (OUT / name).write_text(pre.get_text().rstrip() + "\n", encoding="utf-8")

    img = soup.select_one("#s3 ~ figure img")
    data = img["src"].split("base64,", 1)[1]
    (OUT / "ontology.png").write_bytes(base64.b64decode(data))

    programs = []
    for card in soup.select("#s1 ~ .cards > div"):
        programs.append({
            "code": text(card.find("b")),
            "name": card.find("b").next_sibling.strip(" ·"),
            "summary": text(card.find("p")),
            "key_data": text(card.find("small")).removeprefix("Key data: "),
        })

    scenarios = []
    for btn in soup.select(".sbar .sbtn"):
        scn = soup.find(id=btn["data-scn"])
        meta = {}
        for d in scn.select(".meta > div"):
            label = text(d.find("span"))
            meta[label] = text(d).removeprefix(label).strip()
        steps = []
        for li in scn.select("ol.steps > li.st"):
            hd = li.select_one(".hd")
            body = hd.find_next_sibling("div")
            code = li.select_one("pre code")
            steps.append({
                "kind": [c for c in li["class"] if c != "st"][0],
                "label": text(hd.select_one(".tag")),
                "agent": text(hd.find("b")),
                "tool": text(hd.select_one(".tool")),
                "text": text(body),
                "code": code.get_text().strip() if code else "",
            })
        flags = scn.select_one(".flags")
        scenarios.append({
            "id": btn["data-scn"].removeprefix("scn-").upper(),
            "title": text(btn).split("·", 1)[1].strip(),
            "persona": meta.get("Persona", ""),
            "route": meta.get("Agent route", ""),
            "prompt": text(scn.select_one(".prompt")).strip("“”\""),
            "steps": steps,
            "flags": text(flags).removeprefix("Gaps the agent flags:").strip(),
        })

    agents = [{"name": text(d.find("b")), "role": text(d.find("p"))}
              for d in soup.select(".agents > div")]

    content = {
        "title": text(soup.find("h1")),
        "subtitle": text(soup.select_one("header p")),
        "disclaimer": text(soup.select_one("main > p.note")),
        "programs": programs,
        "programs_overlap": text(soup.select_one("#s1 ~ .cards").find_next_sibling("p")),
        "example_intro": text(soup.find(id="s2").find_next_sibling("p")),
        "example_table": table_rows(soup.find(id="s2").find_next("table")),
        "node_labels": table_rows(table_after(heading(soup, "Node labels"))),
        "bridges": table_rows(table_after(heading(soup, "Cross-program links"))),
        "explore_queries": table_rows(soup.find(id="s6").find_next("table")),
        "reasoning_tests": table_rows(soup.find(id="s7").find_next("table")),
        "failure_checks": text(soup.find(id="s7").find_next("table").find_next_sibling("p")),
        "metric_flow": [text(d) for d in soup.select("#s8 ~ .flow > div")],
        "metric_views": table_rows(table_after(heading(soup, "Views"))),
        "metric_notes": [text(li) for li in table_after(heading(soup, "Views")).find_next("ul").find_all("li")],
        "demo_script": [text(li) for li in soup.find(id="s9").find_next("ol").find_all("li")],
        "agents_intro": text(soup.find(id="s10").find_next_sibling("p")),
        "agents": agents,
        "tools": table_rows(table_after(heading(soup, "Tools"))),
        "pipeline": [text(d) for d in soup.select(".pipe > div")],
        "guardrails": [text(li) for li in heading(soup, "Guardrails").find_next("ul").find_all("li")],
        "scenario_overview": table_rows(table_after(heading(soup, "Scenario overview"))),
        "scenarios": scenarios,
    }
    (OUT / "content.json").write_text(json.dumps(content, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(CODE_BLOCKS)} code files, ontology.png and content.json "
          f"({len(scenarios)} scenarios, {len(content['reasoning_tests'])} tests) to {OUT}")


if __name__ == "__main__":
    main()
