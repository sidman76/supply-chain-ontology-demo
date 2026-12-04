-- =====================================================================
-- Databricks Metric Views for the DTV / DP / CTX Supply Chain Ontology
-- Unity Catalog metric views (CREATE VIEW ... WITH METRICS LANGUAGE YAML)
-- Requires Databricks Runtime 16.4+ / a SQL warehouse with metric views enabled.
--
-- TABLE NAMES ARE PLACEHOLDERS. Replace edf_gold.<schema>.<table> and the
-- column names with the real EDF gold tables for each program.
-- Assumed layout:
--   edf_gold.common : dim_product, dim_material, dim_supplier, dim_customer,
--                     dim_location, fx_rate, fact_value_ledger
--   edf_gold.dtv    : fact_costed_bom_line, fact_dtv_initiative_sku
--   edf_gold.dp     : fact_po_line, fact_procurement_saving
--   edf_gold.ctx    : fact_cost_to_serve, fact_shipment, dim_cts_benchmark
--   edf_gold.xdomain: cross-program views and metric views
-- fx_rate holds one row per (from_currency, fiscal_period), including USD = 1.0.
-- =====================================================================


-- ---------------------------------------------------------------------
-- 1. DTV: Costed BOM  (cost to make, by SKU and material)
--    Grain: one row per BOM line (SKU x material x period, current version)
--    Group by sku_id + fiscal_period to read cost per case.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.dtv.mv_costed_bom
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.dtv.fact_costed_bom_line
filter: is_current = true
joins:
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
  - name: material
    source: edf_gold.common.dim_material
    on: source.material_id = material.material_id
  - name: fx
    source: edf_gold.common.fx_rate
    on: source.currency_code = fx.from_currency AND source.fiscal_period = fx.fiscal_period
dimensions:
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: brand
    expr: product.brand
  - name: category
    expr: product.category
  - name: material_id
    expr: source.material_id
  - name: material_name
    expr: material.material_name
  - name: material_type
    expr: material.material_type
  - name: plant_id
    expr: source.plant_id
  - name: fiscal_period
    expr: source.fiscal_period
  - name: bom_version
    expr: source.bom_version
measures:
  - name: bom_cost_per_case_usd
    expr: SUM(source.qty_per_case * source.unit_cost * fx.rate_to_usd)
  - name: ingredient_cost_per_case_usd
    expr: SUM(CASE WHEN material.material_type = 'Ingredient' THEN source.qty_per_case * source.unit_cost * fx.rate_to_usd ELSE 0 END)
  - name: packaging_cost_per_case_usd
    expr: SUM(CASE WHEN material.material_type = 'Packaging' THEN source.qty_per_case * source.unit_cost * fx.rate_to_usd ELSE 0 END)
  - name: packaging_cost_share
    expr: SUM(CASE WHEN material.material_type = 'Packaging' THEN source.qty_per_case * source.unit_cost * fx.rate_to_usd ELSE 0 END) / NULLIF(SUM(source.qty_per_case * source.unit_cost * fx.rate_to_usd), 0)
  - name: material_count
    expr: COUNT(DISTINCT source.material_id)
$$;


-- ---------------------------------------------------------------------
-- 2. DTV: Initiative value  (savings from redesign, logistics density)
--    Grain: one row per initiative x SKU x period
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.dtv.mv_dtv_initiative_value
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.dtv.fact_dtv_initiative_sku
joins:
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
dimensions:
  - name: initiative_id
    expr: source.initiative_id
  - name: initiative_name
    expr: source.initiative_name
  - name: initiative_status
    expr: source.status
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: category
    expr: product.category
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: cases_volume
    expr: SUM(source.cases_volume)
  - name: mfg_saving_usd
    expr: SUM((source.mfg_cost_per_case_before - source.mfg_cost_per_case_after) * source.cases_volume)
  - name: mfg_saving_per_case_usd
    expr: SUM((source.mfg_cost_per_case_before - source.mfg_cost_per_case_after) * source.cases_volume) / NULLIF(SUM(source.cases_volume), 0)
  - name: cases_per_truck_before
    expr: SUM(source.cases_per_truck_before * source.cases_volume) / NULLIF(SUM(source.cases_volume), 0)
  - name: cases_per_truck_after
    expr: SUM(source.cases_per_truck_after * source.cases_volume) / NULLIF(SUM(source.cases_volume), 0)
  - name: truck_density_gain_pct
    expr: SUM(source.cases_per_truck_after * source.cases_volume) / NULLIF(SUM(source.cases_per_truck_before * source.cases_volume), 0) - 1
$$;


-- ---------------------------------------------------------------------
-- 3. DP: Spend and PO compliance
--    Grain: one row per PO line
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.dp.mv_spend
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.dp.fact_po_line
joins:
  - name: supplier
    source: edf_gold.common.dim_supplier
    on: source.supplier_id = supplier.supplier_id
  - name: material
    source: edf_gold.common.dim_material
    on: source.material_id = material.material_id
  - name: fx
    source: edf_gold.common.fx_rate
    on: source.currency_code = fx.from_currency AND source.fiscal_period = fx.fiscal_period
dimensions:
  - name: supplier_id
    expr: source.supplier_id
  - name: supplier_name
    expr: supplier.supplier_name
  - name: material_id
    expr: source.material_id
  - name: material_name
    expr: material.material_name
  - name: material_type
    expr: material.material_type
  - name: spend_category
    expr: source.spend_category
  - name: contract_id
    expr: source.contract_id
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: spend_usd
    expr: SUM(source.spend_amount * fx.rate_to_usd)
  - name: qty_purchased
    expr: SUM(source.qty)
  - name: avg_unit_price_usd
    expr: SUM(source.spend_amount * fx.rate_to_usd) / NULLIF(SUM(source.qty), 0)
  - name: price_variance_vs_contract_usd
    expr: SUM((source.unit_price - source.contract_price) * source.qty * fx.rate_to_usd)
  - name: po_compliance_pct
    expr: AVG(CASE WHEN source.is_compliant THEN 1.0 ELSE 0.0 END)
  - name: off_contract_spend_usd
    expr: SUM(CASE WHEN source.contract_id IS NULL THEN source.spend_amount * fx.rate_to_usd ELSE 0 END)
  - name: supplier_count
    expr: COUNT(DISTINCT source.supplier_id)
$$;


-- ---------------------------------------------------------------------
-- 4. DP: Procurement savings
--    Grain: one row per saving record
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.dp.mv_procurement_savings
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.dp.fact_procurement_saving
joins:
  - name: material
    source: edf_gold.common.dim_material
    on: source.material_id = material.material_id
  - name: fx
    source: edf_gold.common.fx_rate
    on: source.currency_code = fx.from_currency AND source.fiscal_period = fx.fiscal_period
dimensions:
  - name: contract_id
    expr: source.contract_id
  - name: material_id
    expr: source.material_id
  - name: material_name
    expr: material.material_name
  - name: spend_category
    expr: source.spend_category
  - name: saving_type
    expr: source.saving_type
  - name: saving_status
    expr: source.status
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: savings_usd
    expr: SUM(source.saving_amount * fx.rate_to_usd)
  - name: realized_savings_usd
    expr: SUM(CASE WHEN source.status = 'Realized' THEN source.saving_amount * fx.rate_to_usd ELSE 0 END)
  - name: savings_realization_pct
    expr: SUM(CASE WHEN source.status = 'Realized' THEN source.saving_amount * fx.rate_to_usd ELSE 0 END) / NULLIF(SUM(source.saving_amount * fx.rate_to_usd), 0)
$$;


-- ---------------------------------------------------------------------
-- 5. CTX: Cost to serve and benchmark variance
--    Grain: one row per SKU x customer x location x period
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.ctx.mv_cost_to_serve
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.ctx.fact_cost_to_serve
joins:
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
  - name: customer
    source: edf_gold.common.dim_customer
    on: source.customer_id = customer.customer_id
  - name: location
    source: edf_gold.common.dim_location
    on: source.location_id = location.location_id
  - name: bm
    source: edf_gold.ctx.dim_cts_benchmark
    on: source.channel = bm.channel AND source.fiscal_period = bm.fiscal_period
  - name: fx
    source: edf_gold.common.fx_rate
    on: source.currency_code = fx.from_currency AND source.fiscal_period = fx.fiscal_period
dimensions:
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: customer_id
    expr: source.customer_id
  - name: customer_name
    expr: customer.customer_name
  - name: channel
    expr: source.channel
  - name: location_id
    expr: source.location_id
  - name: location_name
    expr: location.location_name
  - name: region
    expr: location.region
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: cases
    expr: SUM(source.cases)
  - name: total_cts_usd
    expr: SUM((source.freight_cost + source.warehousing_cost + source.delivery_cost + source.merchandising_cost + source.order_handling_cost + source.trade_cost) * fx.rate_to_usd)
  - name: cts_per_case_usd
    expr: SUM((source.freight_cost + source.warehousing_cost + source.delivery_cost + source.merchandising_cost + source.order_handling_cost + source.trade_cost) * fx.rate_to_usd) / NULLIF(SUM(source.cases), 0)
  - name: freight_per_case_usd
    expr: SUM(source.freight_cost * fx.rate_to_usd) / NULLIF(SUM(source.cases), 0)
  - name: delivery_per_case_usd
    expr: SUM(source.delivery_cost * fx.rate_to_usd) / NULLIF(SUM(source.cases), 0)
  - name: merchandising_per_case_usd
    expr: SUM(source.merchandising_cost * fx.rate_to_usd) / NULLIF(SUM(source.cases), 0)
  - name: benchmark_cts_per_case_usd
    expr: SUM(bm.target_cts_per_case * source.cases) / NULLIF(SUM(CASE WHEN bm.target_cts_per_case IS NOT NULL THEN source.cases END), 0)
  - name: cts_variance_vs_benchmark_usd
    expr: SUM((source.freight_cost + source.warehousing_cost + source.delivery_cost + source.merchandising_cost + source.order_handling_cost + source.trade_cost) * fx.rate_to_usd - bm.target_cts_per_case * source.cases) / NULLIF(SUM(CASE WHEN bm.target_cts_per_case IS NOT NULL THEN source.cases END), 0)
  - name: ctx_savings_opportunity_usd
    expr: SUM(GREATEST((source.freight_cost + source.warehousing_cost + source.delivery_cost + source.merchandising_cost + source.order_handling_cost + source.trade_cost) * fx.rate_to_usd - bm.target_cts_per_case * source.cases, 0))
  - name: net_revenue_per_case_usd
    expr: SUM(source.net_revenue * fx.rate_to_usd) / NULLIF(SUM(source.cases), 0)
$$;


-- ---------------------------------------------------------------------
-- 6. CTX: Shipment and freight efficiency (where DP contracts and
--    DTV packaging meet)
--    Grain: one row per shipment
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.ctx.mv_shipment_freight
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.ctx.fact_shipment
joins:
  - name: customer
    source: edf_gold.common.dim_customer
    on: source.customer_id = customer.customer_id
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
  - name: fx
    source: edf_gold.common.fx_rate
    on: source.currency_code = fx.from_currency AND source.fiscal_period = fx.fiscal_period
dimensions:
  - name: lane_id
    expr: source.lane_id
  - name: from_location_id
    expr: source.from_location_id
  - name: customer_name
    expr: customer.customer_name
  - name: channel
    expr: customer.channel
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: freight_contract_id
    expr: source.freight_contract_id
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: cases_shipped
    expr: SUM(source.cases_shipped)
  - name: trucks_used
    expr: SUM(source.trucks_used)
  - name: cases_per_truck
    expr: SUM(source.cases_shipped) / NULLIF(SUM(source.trucks_used), 0)
  - name: truck_utilization_pct
    expr: SUM(source.cases_shipped) / NULLIF(SUM(source.trucks_used * source.truck_capacity_cases), 0)
  - name: freight_cost_usd
    expr: SUM(source.freight_cost * fx.rate_to_usd)
  - name: freight_per_case_usd
    expr: SUM(source.freight_cost * fx.rate_to_usd) / NULLIF(SUM(source.cases_shipped), 0)
  - name: freight_per_truck_usd
    expr: SUM(source.freight_cost * fx.rate_to_usd) / NULLIF(SUM(source.trucks_used), 0)
$$;


-- ---------------------------------------------------------------------
-- 7. CROSS-DOMAIN: SKU x customer economics (DTV + CTX)
--    A plain view joins the two facts at SKU x period grain first,
--    then the metric view sits on top of it.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.xdomain.v_sku_customer_economics AS
WITH bom AS (
  SELECT b.sku_id, b.fiscal_period,
         SUM(b.qty_per_case * b.unit_cost * fx.rate_to_usd) AS mfg_cost_per_case_usd
  FROM edf_gold.dtv.fact_costed_bom_line b
  JOIN edf_gold.common.fx_rate fx
    ON b.currency_code = fx.from_currency AND b.fiscal_period = fx.fiscal_period
  WHERE b.is_current = true
  GROUP BY b.sku_id, b.fiscal_period
)
SELECT c.sku_id, c.customer_id, c.channel, c.location_id, c.fiscal_period, c.cases,
       c.net_revenue * fx.rate_to_usd AS net_revenue_usd,
       bom.mfg_cost_per_case_usd * c.cases AS mfg_cost_usd,
       (c.freight_cost + c.warehousing_cost + c.delivery_cost + c.merchandising_cost
        + c.order_handling_cost + c.trade_cost) * fx.rate_to_usd AS cts_usd
FROM edf_gold.ctx.fact_cost_to_serve c
JOIN edf_gold.common.fx_rate fx
  ON c.currency_code = fx.from_currency AND c.fiscal_period = fx.fiscal_period
LEFT JOIN bom ON c.sku_id = bom.sku_id AND c.fiscal_period = bom.fiscal_period;

CREATE OR REPLACE VIEW edf_gold.xdomain.mv_sku_customer_economics
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.xdomain.v_sku_customer_economics
joins:
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
  - name: customer
    source: edf_gold.common.dim_customer
    on: source.customer_id = customer.customer_id
dimensions:
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: brand
    expr: product.brand
  - name: customer_name
    expr: customer.customer_name
  - name: channel
    expr: source.channel
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: cases
    expr: SUM(source.cases)
  - name: net_revenue_per_case_usd
    expr: SUM(source.net_revenue_usd) / NULLIF(SUM(source.cases), 0)
  - name: mfg_cost_per_case_usd
    expr: SUM(source.mfg_cost_usd) / NULLIF(SUM(source.cases), 0)
  - name: cts_per_case_usd
    expr: SUM(source.cts_usd) / NULLIF(SUM(source.cases), 0)
  - name: pocket_margin_usd
    expr: SUM(source.net_revenue_usd - source.mfg_cost_usd - source.cts_usd)
  - name: pocket_margin_per_case_usd
    expr: SUM(source.net_revenue_usd - source.mfg_cost_usd - source.cts_usd) / NULLIF(SUM(source.cases), 0)
  - name: pocket_margin_pct
    expr: SUM(source.net_revenue_usd - source.mfg_cost_usd - source.cts_usd) / NULLIF(SUM(source.net_revenue_usd), 0)
  - name: unprofitable_cases
    expr: SUM(CASE WHEN source.net_revenue_usd - source.mfg_cost_usd - source.cts_usd < 0 THEN source.cases ELSE 0 END)
$$;


-- ---------------------------------------------------------------------
-- 8. CROSS-DOMAIN: Value & Savings Ledger (DTV + DP + CTX)
--    Grain: one row per benefit claim. Every program writes in USD with
--    the SKU / material / customer it touches, so overlaps are visible.
-- ---------------------------------------------------------------------
CREATE OR REPLACE VIEW edf_gold.xdomain.mv_value_ledger
WITH METRICS
LANGUAGE YAML
AS $$
version: 0.1
source: edf_gold.common.fact_value_ledger
joins:
  - name: product
    source: edf_gold.common.dim_product
    on: source.sku_id = product.sku_id
  - name: material
    source: edf_gold.common.dim_material
    on: source.material_id = material.material_id
dimensions:
  - name: program
    expr: source.program
  - name: benefit_type
    expr: source.benefit_type
  - name: benefit_status
    expr: source.status
  - name: sku_id
    expr: source.sku_id
  - name: sku_name
    expr: product.sku_name
  - name: material_id
    expr: source.material_id
  - name: material_name
    expr: material.material_name
  - name: customer_id
    expr: source.customer_id
  - name: fiscal_period
    expr: source.fiscal_period
measures:
  - name: total_benefit_usd
    expr: SUM(source.benefit_amount_usd)
  - name: realized_benefit_usd
    expr: SUM(CASE WHEN source.status = 'Realized' THEN source.benefit_amount_usd ELSE 0 END)
  - name: dtv_benefit_usd
    expr: SUM(CASE WHEN source.program = 'DTV' THEN source.benefit_amount_usd ELSE 0 END)
  - name: dp_benefit_usd
    expr: SUM(CASE WHEN source.program = 'DP' THEN source.benefit_amount_usd ELSE 0 END)
  - name: ctx_benefit_usd
    expr: SUM(CASE WHEN source.program = 'CTX' THEN source.benefit_amount_usd ELSE 0 END)
  - name: programs_claiming
    expr: COUNT(DISTINCT source.program)
$$;


-- =====================================================================
-- EXAMPLE QUERIES (metric views are queried with MEASURE())
-- =====================================================================

-- Margin per case by customer for one SKU (supports test Q1)
SELECT customer_name, MEASURE(net_revenue_per_case_usd), MEASURE(mfg_cost_per_case_usd),
       MEASURE(cts_per_case_usd), MEASURE(pocket_margin_per_case_usd)
FROM edf_gold.xdomain.mv_sku_customer_economics
WHERE sku_id = 'SKU-1OZ-64' AND fiscal_period = 'FY26-P12'
GROUP BY ALL;

-- Customers above cost-to-serve benchmark (supports Q4, Q6)
SELECT * FROM (
  SELECT customer_name, channel,
         MEASURE(cts_per_case_usd) AS cts_per_case,
         MEASURE(benchmark_cts_per_case_usd) AS benchmark,
         MEASURE(cts_variance_vs_benchmark_usd) AS variance
  FROM edf_gold.ctx.mv_cost_to_serve
  WHERE fiscal_period = 'FY26-P12'
  GROUP BY ALL
) WHERE variance > 0;

-- Materials with benefit claimed by more than one program (supports Q5)
SELECT * FROM (
  SELECT material_name,
         MEASURE(programs_claiming) AS programs,
         MEASURE(dtv_benefit_usd) AS dtv_usd,
         MEASURE(dp_benefit_usd) AS dp_usd
  FROM edf_gold.xdomain.mv_value_ledger
  GROUP BY ALL
) WHERE programs > 1;

-- Freight per case vs truck density by lane (supports Q7, Q8)
SELECT lane_id, freight_contract_id, MEASURE(cases_per_truck), MEASURE(truck_utilization_pct),
       MEASURE(freight_per_truck_usd), MEASURE(freight_per_case_usd)
FROM edf_gold.ctx.mv_shipment_freight
GROUP BY ALL;
