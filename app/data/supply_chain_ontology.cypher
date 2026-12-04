// =====================================================================
// Supply Chain Ontology: DTV (Design to Value), DP (Digital Procurement),
// CTX (Cost to Serve) - Neo4j 5.x
// Illustrative model with SAMPLE data (the chip example). Not PepsiCo data.
// Run in Neo4j Browser or cypher-shell, top to bottom.
// =====================================================================

// ---------- 1. CONSTRAINTS (one unique id per entity type) ----------
CREATE CONSTRAINT supplier_id IF NOT EXISTS FOR (n:Supplier) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT material_id IF NOT EXISTS FOR (n:Material) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT product_id IF NOT EXISTS FOR (n:Product) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT location_id IF NOT EXISTS FOR (n:Location) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT customer_id IF NOT EXISTS FOR (n:Customer) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT dtv_init_id IF NOT EXISTS FOR (n:DTVInitiative) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT consumer_attr_id IF NOT EXISTS FOR (n:ConsumerAttribute) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT recipe_id IF NOT EXISTS FOR (n:Recipe) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT bom_id IF NOT EXISTS FOR (n:CostedBOM) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT pack_id IF NOT EXISTS FOR (n:PackagingSpec) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT po_id IF NOT EXISTS FOR (n:PurchaseOrder) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT contract_id IF NOT EXISTS FOR (n:Contract) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT spendcat_id IF NOT EXISTS FOR (n:SpendCategory) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT procsav_id IF NOT EXISTS FOR (n:ProcurementSaving) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT shipment_id IF NOT EXISTS FOR (n:Shipment) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT cts_id IF NOT EXISTS FOR (n:CostToServe) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT benchmark_id IF NOT EXISTS FOR (n:Benchmark) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ctxsav_id IF NOT EXISTS FOR (n:CTXSaving) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ledger_id IF NOT EXISTS FOR (n:ValueLedger) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT hier_id IF NOT EXISTS FOR (n:ProductHierarchy) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT uom_id IF NOT EXISTS FOR (n:UnitOfMeasure) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT ccy_id IF NOT EXISTS FOR (n:Currency) REQUIRE n.id IS UNIQUE;
CREATE CONSTRAINT period_id IF NOT EXISTS FOR (n:FiscalPeriod) REQUIRE n.id IS UNIQUE;

// ---------- 2. SAMPLE DATA (single statement, safe to re-run) ----------
// --- Shared reference data
MERGE (usd:Currency {id:'USD'}) SET usd.name = 'US Dollar', usd.rate_to_usd = 1.0
MERGE (cs:UnitOfMeasure {id:'CS'}) SET cs.name = 'Case'
MERGE (kg:UnitOfMeasure {id:'KG'}) SET kg.name = 'Kilogram'
MERGE (fp:FiscalPeriod {id:'FY26-P12'}) SET fp.year = 2026, fp.period = 12
MERGE (ph:ProductHierarchy {id:'SNACKS>CHIPS>POTATO'}) SET ph.category = 'Snacks', ph.subcategory = 'Potato Chips'

// --- Shared core
MERGE (sup1:Supplier {id:'SUP-SEAS-01'}) SET sup1.name = 'Sample Seasoning Co.'
MERGE (sup2:Supplier {id:'SUP-FILM-01'}) SET sup2.name = 'Sample Film Co.'
MERGE (sup3:Supplier {id:'SUP-FRT-01'})  SET sup3.name = 'Sample Freight Carrier'
MERGE (mSeas:Material {id:'MAT-SEAS-8'}) SET mSeas.name = 'Seasoning blend (8 ingredients)', mSeas.type = 'Ingredient'
MERGE (mFilm:Material {id:'MAT-FILM-T'}) SET mFilm.name = 'Bag film (thin gauge)', mFilm.type = 'Packaging'
MERGE (mCase:Material {id:'MAT-CASE-S'}) SET mCase.name = 'Corrugated case (small)', mCase.type = 'Packaging'
MERGE (p:Product {id:'SKU-1OZ-64'})
  SET p.name = 'Classic Potato Chips 1 oz x 64', p.pack_size = '1 oz', p.units_per_case = 64,
      p.mfg_cost_per_case_before = 10.00, p.mfg_cost_per_case_after = 9.40
MERGE (plant:Location {id:'LOC-PLANT-01'}) SET plant.name = 'Sample Plant', plant.type = 'Plant'
MERGE (dc:Location {id:'LOC-DC-01'})       SET dc.name = 'Sample Distribution Center', dc.type = 'DC'
MERGE (club:Customer {id:'CUST-CLUB'})     SET club.name = 'Club Store', club.channel = 'Club', club.net_price_per_case = 14.00
MERGE (cstore:Customer {id:'CUST-CSTORE'}) SET cstore.name = 'Convenience Store', cstore.channel = 'C-Store', cstore.net_price_per_case = 16.00

// --- DTV
MERGE (init:DTVInitiative {id:'DTV-2026-014'})
  SET init.name = 'Simplify seasoning, thinner film, right-size bag and case',
      init.status = 'Approved', init.mfg_saving_per_case = 0.60
MERGE (ca1:ConsumerAttribute {id:'CA-CRUNCH'}) SET ca1.name = 'Ridged crunch', ca1.importance = 'High', ca1.decision = 'Keep'
MERGE (ca2:ConsumerAttribute {id:'CA-FULLBAG'}) SET ca2.name = 'Bag looks full', ca2.importance = 'High', ca2.decision = 'Reduce air'
MERGE (ca3:ConsumerAttribute {id:'CA-SEASON'}) SET ca3.name = 'Seasoning complexity', ca3.importance = 'Low', ca3.decision = 'Simplify'
MERGE (rec:Recipe {id:'REC-CLASSIC-V2'}) SET rec.name = 'Classic recipe v2', rec.seasoning_ingredients = 8
MERGE (bom:CostedBOM {id:'BOM-SKU-1OZ-64-V2'}) SET bom.cost_per_case = 9.40, bom.version = 'v2'
MERGE (pk:PackagingSpec {id:'PKG-1OZ-64-V2'})
  SET pk.bag_film_gauge = 'thin', pk.case_volume_l = 24.0,
      pk.cases_per_truck_before = 2000, pk.cases_per_truck_after = 2500

// --- DP
MERGE (sc1:SpendCategory {id:'SC-INGRED'}) SET sc1.name = 'Ingredients'
MERGE (sc2:SpendCategory {id:'SC-PACK'})   SET sc2.name = 'Packaging'
MERGE (sc3:SpendCategory {id:'SC-FREIGHT'}) SET sc3.name = 'Freight & Logistics'
MERGE (k1:Contract {id:'CON-FILM-2026'}) SET k1.name = 'Film supply 2026'
MERGE (k2:Contract {id:'CON-FRT-2026'})  SET k2.name = 'Freight 2026', k2.rate_per_truck = 1600.00
MERGE (po1:PurchaseOrder {id:'PO-450001'}) SET po1.qty = 5000, po1.uom = 'KG', po1.unit_price = 4.20, po1.compliant = true
MERGE (po2:PurchaseOrder {id:'PO-450002'}) SET po2.qty = 20000, po2.uom = 'KG', po2.unit_price = 2.10, po2.compliant = true
MERGE (ps:ProcurementSaving {id:'PS-FILM-2026'}) SET ps.amount_usd = 120000, ps.type = 'Price'

// --- CTX
MERGE (sh1:Shipment {id:'SHP-CLUB-01'})   SET sh1.lane = 'DC-01 to Club', sh1.drop_size_cases = 1800
MERGE (sh2:Shipment {id:'SHP-CSTORE-01'}) SET sh2.lane = 'DC-01 to C-Store route', sh2.drop_size_cases = 12
MERGE (cts1:CostToServe {id:'CTS-CLUB-FY26P12'})
  SET cts1.freight = 0.80, cts1.warehousing = 0.50, cts1.delivery = 0.40, cts1.merchandising = 0.10,
      cts1.order_handling = 0.05, cts1.trade = 1.50, cts1.total_per_case = 3.35
MERGE (cts2:CostToServe {id:'CTS-CSTORE-FY26P12'})
  SET cts2.freight = 0.64, cts2.warehousing = 0.56, cts2.delivery = 1.76, cts2.merchandising = 1.10,
      cts2.order_handling = 0.40, cts2.trade = 0.80, cts2.total_per_case = 5.26,
      cts2.total_per_case_before_dtv = 6.00
MERGE (bm:Benchmark {id:'BM-CSTORE'}) SET bm.name = 'C-Store cost-to-serve target', bm.target_per_case = 5.00
MERGE (cx:CTXSaving {id:'CTX-SAV-CSTORE'}) SET cx.status = 'Opportunity', cx.amount_per_case = 0.26

// --- Value & Savings Ledger
MERGE (led:ValueLedger {id:'LEDGER-FY26'}) SET led.name = 'Value & Savings Ledger FY26'

// ---------- 3. RELATIONSHIPS ----------
// Reference data
MERGE (p)-[:IN_HIERARCHY]->(ph)
MERGE (bom)-[:IN_CURRENCY]->(usd)
MERGE (cts1)-[:IN_PERIOD]->(fp)
MERGE (cts2)-[:IN_PERIOD]->(fp)
MERGE (cts1)-[:PER_UOM]->(cs)
MERGE (cts2)-[:PER_UOM]->(cs)

// Shared core
MERGE (p)-[:MADE_FROM]->(mSeas)
MERGE (p)-[:MADE_FROM]->(mFilm)
MERGE (p)-[:MADE_FROM]->(mCase)
MERGE (mSeas)-[:SOURCED_FROM]->(sup1)
MERGE (mFilm)-[:SOURCED_FROM]->(sup2)
MERGE (p)-[:PRODUCED_AT]->(plant)
MERGE (plant)-[:SHIPS_TO]->(dc)
MERGE (dc)-[:SHIPS_TO]->(club)
MERGE (dc)-[:SHIPS_TO]->(cstore)

// DTV
MERGE (init)-[:REDESIGNS]->(p)
MERGE (init)-[:TESTED_AGAINST]->(ca1)
MERGE (init)-[:TESTED_AGAINST]->(ca2)
MERGE (init)-[:TESTED_AGAINST]->(ca3)
MERGE (init)-[:CHANGES]->(rec)
MERGE (init)-[:CHANGES]->(pk)
MERGE (ca2)-[:SHAPES]->(pk)
MERGE (rec)-[:ROLLS_UP_INTO]->(bom)
MERGE (bom)-[:COSTS]->(p)
MERGE (p)-[:PACKED_IN]->(pk)
MERGE (bom)-[c1:CONSUMES]->(mSeas) SET c1.qty_per_case = 0.10, c1.uom = 'KG'
MERGE (bom)-[c2:CONSUMES]->(mFilm) SET c2.qty_per_case = 0.25, c2.uom = 'KG'
MERGE (bom)-[c3:CONSUMES]->(mCase) SET c3.qty_per_case = 1, c3.uom = 'EA'

// DP
MERGE (po1)-[:ISSUED_TO]->(sup1)
MERGE (po2)-[:ISSUED_TO]->(sup2)
MERGE (po1)-[:CLASSIFIED_AS]->(sc1)
MERGE (po2)-[:CLASSIFIED_AS]->(sc2)
MERGE (k2)-[:CLASSIFIED_AS]->(sc3)
MERGE (po2)-[:GOVERNED_BY]->(k1)
MERGE (k1)-[:DELIVERS]->(ps)
MERGE (k2)-[:WITH_SUPPLIER]->(sup3)

// CTX
MERGE (sh1)-[:FROM_LOCATION]->(dc)
MERGE (sh2)-[:FROM_LOCATION]->(dc)
MERGE (sh1)-[:DELIVERS_TO]->(club)
MERGE (sh2)-[:DELIVERS_TO]->(cstore)
MERGE (sh1)-[:CARRIES]->(p)
MERGE (sh2)-[:CARRIES]->(p)
MERGE (sh1)-[:INCURS]->(cts1)
MERGE (sh2)-[:INCURS]->(cts2)
MERGE (cts1)-[:MEASURED_FOR]->(club)
MERGE (cts2)-[:MEASURED_FOR]->(cstore)
MERGE (cts2)-[:COMPARED_TO]->(bm)
MERGE (bm)-[:IDENTIFIES]->(cx)

// Cross-program bridges
MERGE (po1)-[b1:BUYS]->(mSeas) SET b1.bridge = 'DP->DTV', b1.unit_price = 4.20
MERGE (po2)-[b2:BUYS]->(mFilm) SET b2.bridge = 'DP->DTV', b2.unit_price = 2.10
MERGE (pk)-[b3:SETS_CASES_PER_TRUCK]->(cts2) SET b3.bridge = 'DTV->CTX'
MERGE (pk)-[b4:SETS_CASES_PER_TRUCK]->(cts1) SET b4.bridge = 'DTV->CTX'
MERGE (k2)-[b5:SETS_FREIGHT_RATE]->(sh1) SET b5.bridge = 'DP->CTX'
MERGE (k2)-[b6:SETS_FREIGHT_RATE]->(sh2) SET b6.bridge = 'DP->CTX'

// Ledger
MERGE (init)-[v1:REPORTS_VALUE]->(led) SET v1.program = 'DTV', v1.amount_per_case = 0.60
MERGE (ps)-[v2:REPORTS_SAVINGS]->(led) SET v2.program = 'DP', v2.amount_usd = 120000
MERGE (cx)-[v3:REPORTS_SAVINGS]->(led) SET v3.program = 'CTX', v3.amount_per_case = 0.26;
