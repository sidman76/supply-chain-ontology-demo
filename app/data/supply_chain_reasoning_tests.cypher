// =====================================================================
// Cross-domain multi-hop reasoning tests for the DTV / DP / CTX ontology
// Run after supply_chain_ontology.cypher (sample data). Neo4j 5.x.
// =====================================================================

// Q1  DP -> DTV -> CTX -> Customer  (supplier price shock to customer margin)
MATCH (s:Supplier {id:'SUP-FILM-01'})<-[:ISSUED_TO]-(po:PurchaseOrder)-[b:BUYS]->(m:Material)<-[c:CONSUMES]-(bom:CostedBOM)-[:COSTS]->(p:Product)
MATCH (sh:Shipment)-[:CARRIES]->(p), (sh)-[:INCURS]->(cts:CostToServe)-[:MEASURED_FOR]->(cu:Customer)
WITH s, m, p, bom, cu, cts, c.qty_per_case * b.unit_price * 0.10 AS delta
WITH s, m, p, cu, round(delta, 4) AS bom_increase_per_case, bom.cost_per_case + delta AS new_bom,
     cu.net_price_per_case - (bom.cost_per_case + delta) - cts.total_per_case AS new_margin
RETURN s.name AS supplier, m.name AS material, p.name AS product, bom_increase_per_case,
       round(new_bom, 4) AS new_bom_cost_per_case, cu.name AS customer,
       round(new_margin, 4) AS new_margin_per_case, new_margin < 0 AS turns_negative
ORDER BY customer;

// Q2  DTV -> Packaging -> CTX  (which redesigns lowered cost to serve, for whom)
MATCH (i:DTVInitiative)-[:CHANGES]->(pk:PackagingSpec)-[:SETS_CASES_PER_TRUCK]->(cts:CostToServe)-[:MEASURED_FOR]->(cu:Customer)
RETURN i.id AS initiative, pk.id AS packaging, cu.name AS customer,
       cts.total_per_case_before_dtv AS cts_before, cts.total_per_case AS cts_after,
       round((cts.total_per_case_before_dtv - cts.total_per_case) * 100) / 100 AS cts_reduction_per_case
ORDER BY customer;

// Q3  Consumer insight -> DTV -> Material -> DP  (low-value attributes to suppliers and spend)
MATCH (ca:ConsumerAttribute {importance:'Low'})<-[:TESTED_AGAINST]-(i:DTVInitiative)-[:REDESIGNS]->(p:Product)-[:MADE_FROM]->(m:Material {type:'Ingredient'})
MATCH (m)-[:SOURCED_FROM]->(s:Supplier)
OPTIONAL MATCH (po:PurchaseOrder)-[b:BUYS]->(m)
OPTIONAL MATCH (po)-[:CLASSIFIED_AS]->(sc:SpendCategory)
RETURN ca.name AS attribute, ca.decision AS decision, i.id AS initiative, m.name AS material,
       s.name AS supplier, sc.name AS spend_category, po.id AS po, b.unit_price AS unit_price;

// Q4  DP contract -> Shipment -> CTX -> Benchmark  (who is over target under a freight contract)
MATCH (k:Contract {id:'CON-FRT-2026'})-[:SETS_FREIGHT_RATE]->(sh:Shipment)-[:INCURS]->(cts:CostToServe)-[:MEASURED_FOR]->(cu:Customer)
OPTIONAL MATCH (cts)-[:COMPARED_TO]->(bm:Benchmark)
RETURN cu.name AS customer, cts.total_per_case AS cts_per_case, bm.target_per_case AS target,
       bm IS NOT NULL AS has_benchmark,
       CASE WHEN bm IS NULL THEN null ELSE round((cts.total_per_case - bm.target_per_case) * 100) / 100 END AS gap_per_case
ORDER BY customer;

// Q5  DTV <-> DP double-count check  (materials whose savings are claimed by both programs)
MATCH (i:DTVInitiative)-[:REDESIGNS]->(p:Product)<-[:COSTS]-(:CostedBOM)-[:CONSUMES]->(m:Material)
MATCH (ps:ProcurementSaving)<-[:DELIVERS]-(k:Contract)<-[:GOVERNED_BY]-(:PurchaseOrder)-[:BUYS]->(m)
RETURN m.name AS material, i.id AS dtv_initiative, k.id AS dp_contract, ps.id AS dp_saving, ps.amount_usd AS dp_saving_usd;

// Q6  CTX -> Customer -> Network -> Product -> Material -> Supplier  (root cause upstream of a CTS overrun)
MATCH (cts:CostToServe)-[:COMPARED_TO]->(bm:Benchmark) WHERE cts.total_per_case > bm.target_per_case
MATCH (cts)-[:MEASURED_FOR]->(cu:Customer)<-[:SHIPS_TO]-(dc:Location)<-[:SHIPS_TO]-(plant:Location {type:'Plant'})<-[:PRODUCED_AT]-(p:Product)-[:MADE_FROM]->(m:Material)
OPTIONAL MATCH (m)-[:SOURCED_FROM]->(s:Supplier)
RETURN cu.name AS customer, dc.name AS dc, plant.name AS plant, p.name AS product,
       m.name AS material, coalesce(s.name, 'NO SUPPLIER LINKED') AS supplier
ORDER BY material;

// Q7  Consumer insight -> Packaging -> Product -> Shipment -> Customer  (who benefits from denser trucks)
MATCH (ca:ConsumerAttribute {name:'Bag looks full'})-[:SHAPES]->(pk:PackagingSpec)<-[:PACKED_IN]-(p:Product)<-[:CARRIES]-(sh:Shipment)-[:DELIVERS_TO]->(cu:Customer)
RETURN ca.name AS attribute, pk.id AS packaging, pk.cases_per_truck_before AS before, pk.cases_per_truck_after AS after,
       round((toFloat(pk.cases_per_truck_after) / pk.cases_per_truck_before - 1) * 100) AS pct_more_cases_per_truck,
       collect(DISTINCT cu.name) AS customers;

// Q8  DP contract + DTV packaging -> CTX  (derived vs recorded freight per case; data consistency)
MATCH (k:Contract)-[:SETS_FREIGHT_RATE]->(sh:Shipment)-[:INCURS]->(cts:CostToServe)<-[:SETS_CASES_PER_TRUCK]-(pk:PackagingSpec)
MATCH (cts)-[:MEASURED_FOR]->(cu:Customer)
WITH cu, k, pk, cts, round(k.rate_per_truck / pk.cases_per_truck_after, 2) AS derived
RETURN cu.name AS customer, k.rate_per_truck AS rate_per_truck, pk.cases_per_truck_after AS cases_per_truck,
       derived AS derived_freight_per_case, cts.freight AS recorded_freight_per_case,
       CASE WHEN abs(derived - cts.freight) > 0.01 THEN 'MISMATCH' ELSE 'OK' END AS check
ORDER BY customer;

// Q9  Ledger -> each program -> Product  (trace every reported benefit back to the SKU)
MATCH (src)-[r:REPORTS_VALUE|REPORTS_SAVINGS]->(:ValueLedger)
MATCH (p:Product {id:'SKU-1OZ-64'})
MATCH sp = shortestPath((src)-[*..8]-(p))
WHERE none(n IN nodes(sp) WHERE n:ValueLedger)
RETURN r.program AS program, src.id AS source, r.amount_usd AS amount_usd, r.amount_per_case AS amount_per_case,
       [n IN nodes(sp) | coalesce(n.name, n.id)] AS trace, length(sp) AS hops
ORDER BY program;
