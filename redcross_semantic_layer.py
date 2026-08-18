# Databricks notebook source
# MAGIC %md
# MAGIC # Canadian Red Cross — Semantic Layer & Metric View Demo
# MAGIC
# MAGIC Built for the CRC Genie / semantic-layer conversation. This notebook stands up a small
# MAGIC **star schema** (dimensions + fact) and a governed **Metric View** on top of it, in:
# MAGIC
# MAGIC `ramin_serverless_aws_catalog.red_cross`  (all demo objects are prefixed `demo_`)
# MAGIC
# MAGIC ## The idea in one line
# MAGIC The **joins, keys, and hierarchies** live in the data model (Gold layer). The
# MAGIC **Metric View** is the "define-once" semantic contract on top — the same definitions
# MAGIC feed **Genie, AI/BI dashboards, and Power BI**. This is exactly what the CRC Data
# MAGIC Architecture Playbook asks for: *"All business logic must be defined once in the
# MAGIC semantic layer. Downstream tools must not reimplement or override logic."*

# COMMAND ----------

# MAGIC %md
# MAGIC ## Concepts cheat-sheet
# MAGIC
# MAGIC | Term | In this demo |
# MAGIC |---|---|
# MAGIC | **Fact** | `demo_fact_donation` — one row per donation; holds FKs + numeric **measures** |
# MAGIC | **Dimension** | `demo_dim_donor / _date / _geography / _campaign` — the descriptive "by what?" context |
# MAGIC | **Primary key (PK)** | e.g. `donor_key` in `demo_dim_donor` |
# MAGIC | **Foreign key (FK)** | e.g. `donor_key` in the fact — this **is** the join |
# MAGIC | **Surrogate key** | integer we generate (`donor_key = 501`), stable forever |
# MAGIC | **Natural key** | source-system id (`donor_id = 'D-00231'`) |
# MAGIC | **Hierarchy** | `City → Province → Country → Region`; `Day → Fiscal Quarter → Fiscal Year` |
# MAGIC | **Metric / measure** | agreed calculation defined once (`Net Revenue = SUM(amount - fee)`) |
# MAGIC | **Star schema** | one fact in the middle, dimensions around it |

# COMMAND ----------

CATALOG = "ramin_serverless_aws_catalog"
SCHEMA  = "red_cross"
spark.sql(f"USE CATALOG {CATALOG}")
spark.sql(f"USE SCHEMA {SCHEMA}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 1. Dimensions
# MAGIC ### 1a. `demo_dim_date` — governed fiscal calendar (the "semantic backbone" for time)
# MAGIC Note 2026-04-15 is **calendar year 2026** but **fiscal year FY2027** (CRC fiscal year starts April 1).
# MAGIC Without one governed calendar, two analysts get two different "this year" answers.

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE TABLE demo_dim_date (
  date_key          INT     COMMENT 'Surrogate key yyyyMMdd (primary key)',
  full_date         DATE    COMMENT 'Calendar date',
  calendar_year     INT     COMMENT 'Calendar year (Jan-Dec)',
  fiscal_year       STRING  COMMENT 'Red Cross fiscal year (starts April 1)',
  fiscal_quarter    STRING  COMMENT 'Fiscal quarter',
  fiscal_year_start DATE    COMMENT 'First day of the fiscal year (drives new-donor logic)'
) COMMENT 'Date dimension with governed fiscal calendar'
""")
spark.sql("""
INSERT OVERWRITE demo_dim_date VALUES
  (20260415, DATE'2026-04-15', 2026, 'FY2027', 'Q1', DATE'2026-04-01'),
  (20260620, DATE'2026-06-20', 2026, 'FY2027', 'Q1', DATE'2026-04-01'),
  (20260701, DATE'2026-07-01', 2026, 'FY2027', 'Q2', DATE'2026-04-01'),
  (20260702, DATE'2026-07-02', 2026, 'FY2027', 'Q2', DATE'2026-04-01')
""")
display(spark.table("demo_dim_date"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1b. `demo_dim_donor`
# MAGIC `donor_type` is a safe **grouping** dimension (low cardinality). `donor_name` is PII —
# MAGIC kept in the table for operational lookups but deliberately **not** exposed as a semantic dimension.
# MAGIC `first_gift_date` powers the **New Donor** metric.

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE TABLE demo_dim_donor (
  donor_key       INT     COMMENT 'Surrogate primary key',
  donor_id        STRING  COMMENT 'Natural / business key from the source system',
  donor_name      STRING  COMMENT 'PII — not exposed as a semantic dimension',
  donor_type      STRING  COMMENT 'Individual or Corporate — grouping dimension',
  first_gift_date DATE    COMMENT 'First-ever gift date — drives New Donor metrics'
) COMMENT 'Donor dimension'
""")
spark.sql("""
INSERT OVERWRITE demo_dim_donor VALUES
  (501, 'D-00231', 'Jane Smith', 'Individual', DATE'2019-03-01'),
  (502, 'D-00232', 'ACME Corp',  'Corporate',  DATE'2022-11-15'),
  (503, 'D-00233', 'John Doe',   'Individual', DATE'2026-07-01')
""")
display(spark.table("demo_dim_donor"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1c. `demo_dim_geography` — location hierarchy (City → Province → Country → Region)

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE TABLE demo_dim_geography (
  geo_key   INT     COMMENT 'Surrogate primary key',
  city      STRING  COMMENT 'City — lowest level',
  province  STRING  COMMENT 'Province/State',
  country   STRING  COMMENT 'Country',
  region    STRING  COMMENT 'Region — highest level'
) COMMENT 'Governed geography hierarchy'
""")
spark.sql("""
INSERT OVERWRITE demo_dim_geography VALUES
  (12, 'Toronto',   'Ontario',          'Canada', 'East'),
  (8,  'Calgary',   'Alberta',          'Canada', 'West'),
  (45, 'Vancouver', 'British Columbia', 'Canada', 'West')
""")
display(spark.table("demo_dim_geography"))

# COMMAND ----------

# MAGIC %md
# MAGIC ### 1d. `demo_dim_campaign` — a slice-by dimension (enables ROI metrics if a cost column is added later)

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE TABLE demo_dim_campaign (
  campaign_key   INT     COMMENT 'Surrogate primary key',
  campaign_id    STRING  COMMENT 'Natural key',
  campaign_name  STRING  COMMENT 'Campaign display name — grouping dimension',
  channel        STRING  COMMENT 'Acquisition channel — grouping dimension'
) COMMENT 'Campaign dimension'
""")
spark.sql("""
INSERT OVERWRITE demo_dim_campaign VALUES
  (3, 'C-100', 'Spring Appeal 2026',   'Email'),
  (5, 'C-102', 'Wildfire Relief 2026', 'Web')
""")
display(spark.table("demo_dim_campaign"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 2. Fact table — `demo_fact_donation`
# MAGIC Grain = **one donation**. Holds only **foreign keys** + **measures** (no descriptive text —
# MAGIC that lives in the dimensions). This is the center of the star.

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE TABLE demo_fact_donation (
  donation_id     INT           COMMENT 'Degenerate key — one row per donation',
  donor_key       INT           COMMENT 'FK -> demo_dim_donor.donor_key',
  date_key        INT           COMMENT 'FK -> demo_dim_date.date_key',
  geo_key         INT           COMMENT 'FK -> demo_dim_geography.geo_key',
  campaign_key    INT           COMMENT 'FK -> demo_dim_campaign.campaign_key',
  donation_amount DECIMAL(12,2) COMMENT 'Gross donation amount (measure)',
  fee_amount      DECIMAL(12,2) COMMENT 'Processing fee (measure)'
) COMMENT 'Donation fact table'
""")
spark.sql("""
INSERT OVERWRITE demo_fact_donation VALUES
  (1001, 501, 20260415, 12, 3, 250.00,  7.50),
  (1002, 502, 20260415, 8,  3, 100.00,  3.00),
  (1003, 501, 20260620, 12, 5, 500.00,  15.00),
  (1004, 503, 20260701, 8,  5, 1000.00, 30.00),
  (1005, 502, 20260702, 45, 5, 50.00,   1.50)
""")
display(spark.table("demo_fact_donation"))

# COMMAND ----------

# MAGIC %md
# MAGIC ## 3. Declare PK / FK constraints — capture how the tables connect
# MAGIC Databricks supports **informational** PK/FK constraints on Delta/UC tables. They are not
# MAGIC enforced at write time (an orphan FK will still insert), but they:
# MAGIC - document the star schema as the canonical relationship graph,
# MAGIC - light up the **Entity Relationship (ER) diagram** in Catalog Explorer,
# MAGIC - give Genie, BI tools, and the optimizer the join graph to reason about.
# MAGIC
# MAGIC A PK column must be `NOT NULL` first. Add `RELY` only when the data is genuinely clean.

# COMMAND ----------

# Primary keys require NOT NULL columns first
spark.sql("ALTER TABLE demo_dim_date      ALTER COLUMN date_key     SET NOT NULL")
spark.sql("ALTER TABLE demo_dim_donor     ALTER COLUMN donor_key    SET NOT NULL")
spark.sql("ALTER TABLE demo_dim_geography ALTER COLUMN geo_key      SET NOT NULL")
spark.sql("ALTER TABLE demo_dim_campaign  ALTER COLUMN campaign_key SET NOT NULL")

# Primary keys (use IF NOT EXISTS so the cell is re-runnable)
spark.sql("ALTER TABLE demo_dim_date       ADD CONSTRAINT IF NOT EXISTS pk_date     PRIMARY KEY (date_key)")
spark.sql("ALTER TABLE demo_dim_donor      ADD CONSTRAINT IF NOT EXISTS pk_donor    PRIMARY KEY (donor_key)")
spark.sql("ALTER TABLE demo_dim_geography  ADD CONSTRAINT IF NOT EXISTS pk_geo      PRIMARY KEY (geo_key)")
spark.sql("ALTER TABLE demo_dim_campaign   ADD CONSTRAINT IF NOT EXISTS pk_campaign PRIMARY KEY (campaign_key)")

# Foreign keys on the fact -> each dimension's PK
spark.sql("ALTER TABLE demo_fact_donation ADD CONSTRAINT IF NOT EXISTS fk_donor    FOREIGN KEY (donor_key)    REFERENCES demo_dim_donor(donor_key)")
spark.sql("ALTER TABLE demo_fact_donation ADD CONSTRAINT IF NOT EXISTS fk_date     FOREIGN KEY (date_key)     REFERENCES demo_dim_date(date_key)")
spark.sql("ALTER TABLE demo_fact_donation ADD CONSTRAINT IF NOT EXISTS fk_geo      FOREIGN KEY (geo_key)      REFERENCES demo_dim_geography(geo_key)")
spark.sql("ALTER TABLE demo_fact_donation ADD CONSTRAINT IF NOT EXISTS fk_campaign FOREIGN KEY (campaign_key) REFERENCES demo_dim_campaign(campaign_key)")
print("PK/FK constraints added.")

# COMMAND ----------

# MAGIC %md
# MAGIC ### 3b. Read the relationships back
# MAGIC Unity Catalog exposes the PK/FK graph through `information_schema`, so the model is
# MAGIC queryable — and Catalog Explorer draws the ER diagram from the same metadata.

# COMMAND ----------

# MAGIC %sql
# MAGIC -- The FK -> PK wiring: which fact column references which dimension
# MAGIC SELECT rc.constraint_name,
# MAGIC        kcu.table_name  AS fact_table,
# MAGIC        kcu.column_name AS fk_column,
# MAGIC        rc.unique_constraint_name AS references_pk
# MAGIC FROM ramin_serverless_aws_catalog.information_schema.referential_constraints rc
# MAGIC JOIN ramin_serverless_aws_catalog.information_schema.key_column_usage kcu
# MAGIC   ON rc.constraint_name = kcu.constraint_name
# MAGIC WHERE kcu.table_schema = 'red_cross' AND kcu.table_name = 'demo_fact_donation'
# MAGIC ORDER BY fk_column;

# COMMAND ----------

# MAGIC %md
# MAGIC ## 4. The Metric View — the semantic layer
# MAGIC `CREATE VIEW ... WITH METRICS LANGUAGE YAML`. This encodes the **joins**, the
# MAGIC **dimensions** (grouping attributes incl. hierarchies), and the **measures** (governed
# MAGIC metrics) once. Genie, AI/BI, and Power BI all read the same definitions.
# MAGIC
# MAGIC Note: join aliases (`dt`, `geo`, `camp`, `dnr`) are intentionally different from the
# MAGIC dimension names (`Fiscal Year`, `Region`, `Campaign`, `Donor Type`) — a name collision
# MAGIC makes the engine try to read the dimension as a struct field and errors out.

# COMMAND ----------

spark.sql("""
CREATE OR REPLACE VIEW demo_donation_metrics
WITH METRICS
LANGUAGE YAML
COMMENT 'Governed semantic layer for Red Cross donations — define metrics once, reuse in Genie / AI-BI / Power BI'
AS $$
version: 0.1
source: ramin_serverless_aws_catalog.red_cross.demo_fact_donation

joins:
  - name: dt
    source: ramin_serverless_aws_catalog.red_cross.demo_dim_date
    on: source.date_key = dt.date_key
  - name: geo
    source: ramin_serverless_aws_catalog.red_cross.demo_dim_geography
    on: source.geo_key = geo.geo_key
  - name: camp
    source: ramin_serverless_aws_catalog.red_cross.demo_dim_campaign
    on: source.campaign_key = camp.campaign_key
  - name: dnr
    source: ramin_serverless_aws_catalog.red_cross.demo_dim_donor
    on: source.donor_key = dnr.donor_key

dimensions:
  - name: Region
    expr: geo.region
  - name: Province
    expr: geo.province
  - name: City
    expr: geo.city
  - name: Fiscal Year
    expr: dt.fiscal_year
  - name: Fiscal Quarter
    expr: dt.fiscal_quarter
  - name: Campaign
    expr: camp.campaign_name
  - name: Channel
    expr: camp.channel
  - name: Donor Type
    expr: dnr.donor_type

measures:
  - name: Total Revenue
    expr: SUM(source.donation_amount)
  - name: Net Revenue
    expr: SUM(source.donation_amount - source.fee_amount)
  - name: Gift Count
    expr: COUNT(source.donation_id)
  - name: Average Gift
    expr: SUM(source.donation_amount - source.fee_amount) / COUNT(source.donation_id)
  - name: Distinct Donors
    expr: COUNT(DISTINCT source.donor_key)
  - name: New Donor Count
    expr: COUNT(DISTINCT CASE WHEN dnr.first_gift_date >= dt.fiscal_year_start THEN source.donor_key END)
$$
""")
print("Metric view demo_donation_metrics created.")

# COMMAND ----------

# MAGIC %md
# MAGIC ## 5. Query the semantic layer
# MAGIC Measures are read with the **`MEASURE()`** function. Notice you never write a SUM, a join,
# MAGIC or a fiscal-year filter by hand — the metric view already knows them.
# MAGIC
# MAGIC ### Q1 — Net Revenue by Region, FY2027 Q1

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT Region, MEASURE(`Net Revenue`) AS net_revenue
# MAGIC FROM demo_donation_metrics
# MAGIC WHERE `Fiscal Year` = 'FY2027' AND `Fiscal Quarter` = 'Q1'
# MAGIC GROUP BY Region ORDER BY Region;

# COMMAND ----------

# MAGIC %md
# MAGIC ### Q2 — Net Revenue + Distinct Donors by Channel, FY2027
# MAGIC **Teaching point:** Email shows 2 distinct donors, Web shows 3, but the org-wide total
# MAGIC (Q3) is **3, not 5** — Jane gave through both channels. Distinct counts are **non-additive**,
# MAGIC which is exactly why they must be a governed metric defined once, not re-derived per report.

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT Channel,
# MAGIC        MEASURE(`Net Revenue`)     AS net_revenue,
# MAGIC        MEASURE(`Distinct Donors`) AS distinct_donors
# MAGIC FROM demo_donation_metrics
# MAGIC WHERE `Fiscal Year` = 'FY2027'
# MAGIC GROUP BY Channel ORDER BY Channel;

# COMMAND ----------

# MAGIC %md
# MAGIC ### Q3 — Org-wide Distinct Donors + New Donors, FY2027

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT MEASURE(`Distinct Donors`) AS distinct_donors,
# MAGIC        MEASURE(`New Donor Count`) AS new_donors,
# MAGIC        MEASURE(`Net Revenue`)     AS net_revenue
# MAGIC FROM demo_donation_metrics
# MAGIC WHERE `Fiscal Year` = 'FY2027';

# COMMAND ----------

# MAGIC %md
# MAGIC ### Q4 — Net Revenue by Donor Type

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT `Donor Type`, MEASURE(`Net Revenue`) AS net_revenue
# MAGIC FROM demo_donation_metrics
# MAGIC GROUP BY `Donor Type` ORDER BY `Donor Type`;

# COMMAND ----------

# MAGIC %md
# MAGIC ## 6. Next steps for the CRC demo
# MAGIC 1. **Point Genie at this Metric View** — create a Genie space, add `demo_donation_metrics`
# MAGIC    as a trusted asset, and ask *"net fundraising revenue by region this fiscal year"* in
# MAGIC    plain English. Genie uses the governed measures/dimensions instead of guessing SQL.
# MAGIC 2. **Connect Power BI** to the same Metric View via the SQL Warehouse — same numbers,
# MAGIC    no re-implemented logic (directly satisfies the Playbook's "define once" rule).
# MAGIC 3. **Add a Campaign cost column** to show a `Cost per Dollar Raised` / ROI measure.
# MAGIC 4. Swap the demo dimensions for CRC's real Gold tables (`donors`, `campaigns`, ...) when ready.
