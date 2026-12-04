// Q1. See the whole model (schema view)
CALL db.schema.visualization();

// Q2. Follow one DTV initiative across all three programs
MATCH (i:DTVInitiative {id:'DTV-2026-014'})-[:REDESIGNS]->(p:Product)
OPTIONAL MATCH (p)<-[:COSTS]-(bom:CostedBOM)-[c:CONSUMES]->(m:Material)<-[b:BUYS]-(po:PurchaseOrder)
OPTIONAL MATCH (i)-[:CHANGES]->(pk:PackagingSpec)-[:SETS_CASES_PER_TRUCK]->(cts:CostToServe)-[:MEASURED_FOR]->(cu:Customer)
RETURN i.name AS initiative, p.name AS product, bom.cost_per_case AS bom_cost_per_case,
       collect(DISTINCT m.name + ' @ $' + toString(b.unit_price)) AS materials_bought,
       collect(DISTINCT cu.name + ': $' + toString(cts.total_per_case) + '/case') AS cost_to_serve;

// Q3. Margin per case by customer (net price - manufacturing - cost to serve)
MATCH (cts:CostToServe)-[:MEASURED_FOR]->(cu:Customer), (sh:Shipment)-[:INCURS]->(cts), (sh)-[:CARRIES]->(p:Product)
RETURN cu.name AS customer, cu.net_price_per_case AS price,
       p.mfg_cost_per_case_after AS mfg_cost, cts.total_per_case AS cost_to_serve,
       round((cu.net_price_per_case - p.mfg_cost_per_case_after - cts.total_per_case) * 100) / 100 AS margin_per_case
ORDER BY margin_per_case;

// Q4. Cost to serve vs benchmark
MATCH (cts:CostToServe)-[:COMPARED_TO]->(bm:Benchmark), (cts)-[:MEASURED_FOR]->(cu:Customer)
RETURN cu.name AS customer, cts.total_per_case AS actual, bm.target_per_case AS target,
       round((cts.total_per_case - bm.target_per_case) * 100) / 100 AS variance_per_case;

// Q5. All cross-program bridges
MATCH (a)-[r]->(b) WHERE r.bridge IS NOT NULL
RETURN r.bridge AS bridge, labels(a)[0] AS from_type, a.id AS from_id, type(r) AS relationship,
       labels(b)[0] AS to_type, b.id AS to_id
ORDER BY bridge;

// Q6. What each program reports into the Value & Savings Ledger
MATCH (src)-[r:REPORTS_VALUE|REPORTS_SAVINGS]->(l:ValueLedger)
RETURN r.program AS program, labels(src)[0] AS source, src.id AS source_id,
       r.amount_per_case AS per_case, r.amount_usd AS usd;

// Q7. Impact analysis: if this supplier's price changes, which products and customers are affected?
MATCH (s:Supplier {id:'SUP-FILM-01'})<-[:SOURCED_FROM]-(m:Material)<-[:CONSUMES]-(:CostedBOM)-[:COSTS]->(p:Product)
OPTIONAL MATCH (sh:Shipment)-[:CARRIES]->(p), (sh)-[:DELIVERS_TO]->(cu:Customer)
RETURN s.name AS supplier, m.name AS material, p.name AS product, collect(DISTINCT cu.name) AS customers_affected;

// Reset (optional): remove all sample data
// MATCH (n) DETACH DELETE n;
