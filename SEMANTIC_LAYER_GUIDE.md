# Semantic Layer & Metric Views — CRC Guide

A self-contained explainer for the Canadian Red Cross (CRC) Genie / semantic-layer
conversation. It answers three questions that came up in prep:

1. What does CRC actually mean by "semantic"?
2. What are the core data-modeling concepts (fact, dimension, keys, hierarchy, metric, star schema)?
3. How is all of this expressed in Databricks so Genie, AI/BI, and Power BI reuse it?

The companion notebook `redcross_semantic_layer` builds every object described here in
`ramin_serverless_aws_catalog.red_cross` (all demo objects prefixed `demo_`).

---

## 1. What "semantic" means for CRC

CRC's own Data Architecture Playbook defines it for us, so we don't have to guess:

> "Bronze → Silver → Gold → **Semantic** … Semantic: Curated, governed consumption layer."

> "**All business logic (calculations, filters, hierarchies) must be defined once in the
> semantic layer. Downstream tools (Power BI) must not reimplement or override logic.**"

> "Power BI connects through domain-specific semantic models. These models define **shared
> metrics, KPIs, and business rules**, giving all reports a single, consistent source of truth."

**Common misconception:** "semantic" is just the relationships between tables (primary keys,
joins, dimensions).

**Reality:** joins and keys are the *plumbing underneath* the semantic layer. What CRC means
by "semantic" is a **governed business-logic layer on top of the model** — metrics, KPIs,
business definitions, and hierarchies, defined once and reused everywhere. Joins/keys live in
the Gold dimensional model; the semantic layer is the business-facing contract above it.

So your instinct was partly right: dimensions and hierarchies *are* in scope — but as the
*inputs* to consistent metrics, not as the definition of "semantic" itself.

---

## 2. Core concepts (cheat-sheet)

| Term | Plain meaning | In our example |
|---|---|---|
| **Fact** | The measurable business events; long and skinny, grows forever | `demo_fact_donation` — one row per donation |
| **Dimension** | The descriptive "by what?" context; short and wide, changes slowly | donor, date, geography, campaign |
| **Measure** | A numeric value you aggregate | `donation_amount`, `fee_amount` |
| **Primary key (PK)** | Uniquely identifies a row in a table | `donor_key` in `demo_dim_donor` |
| **Foreign key (FK)** | Points to a dimension's PK — this *is* the join | `donor_key` in the fact |
| **Surrogate key** | A meaningless integer we generate, stable forever | `donor_key = 501` |
| **Natural / business key** | The ID from the source system (can change) | `donor_id = 'D-00231'` |
| **Hierarchy** | An ordered drill path inside a dimension | City → Province → Country → Region |
| **Metric** | An agreed calculation + business rules, defined once | `Net Revenue = SUM(amount - fee)` |
| **Star schema** | One fact in the middle, dimensions around it (looks like a star) | see below |

### The star schema

```
                  dim_date
                     |
   dim_donor ---  fact_donation  --- dim_campaign
                     |
                dim_geography
```

The fact stores **keys, not names**. "Who" and "where" live in the dimensions — so a name is
stored once and fixed in one place.

---

## 3. Sample data

### Fact: `demo_fact_donation` (keys + measures)

| donation_id | donor_key | date_key | geo_key | campaign_key | donation_amount | fee_amount |
|---|---|---|---|---|---|---|
| 1001 | 501 | 20260415 | 12 | 3 | 250.00 | 7.50 |
| 1002 | 502 | 20260415 | 8  | 3 | 100.00 | 3.00 |
| 1003 | 501 | 20260620 | 12 | 5 | 500.00 | 15.00 |
| 1004 | 503 | 20260701 | 8  | 5 | 1000.00 | 30.00 |
| 1005 | 502 | 20260702 | 45 | 5 | 50.00 | 1.50 |

### `demo_dim_donor`

| donor_key | donor_id | donor_name | donor_type | first_gift_date |
|---|---|---|---|---|
| 501 | D-00231 | Jane Smith | Individual | 2019-03-01 |
| 502 | D-00232 | ACME Corp | Corporate | 2022-11-15 |
| 503 | D-00233 | John Doe | Individual | 2026-07-01 |

### `demo_dim_campaign`

| campaign_key | campaign_id | campaign_name | channel |
|---|---|---|---|
| 3 | C-100 | Spring Appeal 2026 | Email |
| 5 | C-102 | Wildfire Relief 2026 | Web |

### `demo_dim_geography` (location hierarchy)

| geo_key | city | province | country | region |
|---|---|---|---|---|
| 12 | Toronto | Ontario | Canada | East |
| 8  | Calgary | Alberta | Canada | West |
| 45 | Vancouver | British Columbia | Canada | West |

### `demo_dim_date` (governed fiscal calendar — the "semantic backbone")

| date_key | full_date | calendar_year | fiscal_year | fiscal_quarter |
|---|---|---|---|---|
| 20260415 | 2026-04-15 | 2026 | FY2027 | Q1 |
| 20260620 | 2026-06-20 | 2026 | FY2027 | Q1 |
| 20260701 | 2026-07-01 | 2026 | FY2027 | Q2 |
| 20260702 | 2026-07-02 | 2026 | FY2027 | Q2 |

**Why a governed calendar matters:** 2026-04-15 is *calendar* year 2026 but *fiscal* year
FY2027 (CRC's fiscal year starts April 1). Without one shared table, two analysts get two
different "this year" answers.

---

## 4. Keys and joins (the plumbing)

- **Join:** `fact_donation.donor_key = dim_donor.donor_key` (FK → PK).
- Best practice: joins go through **surrogate keys** (`donor_key`), not natural keys
  (`donor_id`), because natural keys from source systems can change or be reused.

This FK→PK wiring is exactly the "relationships between tables" that gets conflated with
"semantic" — real and necessary, but it is the substrate, not the semantic layer itself.

---

## 4b. Capturing joins, PKs, and FKs in Databricks (how tables connect)

Common question: *is there a way to capture primary keys, foreign keys, and how tables are
connected in Databricks?* Yes — in two complementary places, for two different purposes.

| | Table-level PK/FK constraints (Unity Catalog) | Metric View `joins:` |
|---|---|---|
| **Captures** | How tables connect *in general* — the canonical PK/FK graph | How tables connect *for one semantic model* |
| **Scope** | The whole catalog, tool-agnostic | Just that metric view |
| **Enforced?** | No — **informational** (add `RELY` only if data truly satisfies them) | N/A — resolved at query time |
| **Read by** | Catalog Explorer ER diagram, Genie, the optimizer, BI tools, `information_schema` | The metric-view engine + Genie/BI over that view |
| **Best for** | The durable "system of record" for relationships | Making a fact + dimensions queryable as governed metrics |

**Use both:** declare PK/FK at the table level as the source of truth; the Metric View's
`joins` then re-express the same relationships for that specific model.

### Declaring PK / FK constraints (applied to the demo tables)

```sql
-- PK columns must be NOT NULL first
ALTER TABLE demo_dim_donor ALTER COLUMN donor_key SET NOT NULL;
ALTER TABLE demo_dim_donor ADD CONSTRAINT pk_donor PRIMARY KEY (donor_key);
-- ... same for dim_date, dim_geography, dim_campaign

-- Foreign keys on the fact point back to each dimension's PK
ALTER TABLE demo_fact_donation
  ADD CONSTRAINT fk_donor FOREIGN KEY (donor_key)
  REFERENCES demo_dim_donor(donor_key);
-- ... fk_date, fk_geo, fk_campaign likewise
```

Important nuance to be honest about with CRC: these constraints are **informational, not
enforced** — Databricks will not reject an orphan foreign key on write. They document intent,
light up the ER diagram, and let the optimizer / Genie reason about relationships. Add the
`RELY` keyword only when the data is genuinely clean, so the optimizer can trust them for
query rewrites.

### Reading the relationships back (the join graph as data)

Unity Catalog exposes everything through `information_schema`, so the model is queryable:

```sql
-- All PK/FK constraints in the schema
SELECT table_name, constraint_name, constraint_type
FROM ramin_serverless_aws_catalog.information_schema.table_constraints
WHERE table_schema = 'red_cross' AND table_name LIKE 'demo_%';

-- The FK -> PK wiring (which fact column references which dimension)
SELECT rc.constraint_name, kcu.table_name AS fact_table,
       kcu.column_name AS fk_column, rc.unique_constraint_name AS references_pk
FROM ramin_serverless_aws_catalog.information_schema.referential_constraints rc
JOIN ramin_serverless_aws_catalog.information_schema.key_column_usage kcu
  ON rc.constraint_name = kcu.constraint_name
WHERE kcu.table_schema = 'red_cross' AND kcu.table_name = 'demo_fact_donation';
```

`SHOW CREATE TABLE demo_fact_donation` also prints the four `FOREIGN KEY ... REFERENCES ...`
clauses, and **Catalog Explorer renders these as an Entity Relationship (ER) diagram** — the
visual "how the tables connect" view.

### Three distinct ways relationships live in Databricks (don't conflate them)

1. **PK/FK constraints** — the *logical* model: which keys identify rows and how tables relate.
   Declared, informational.
2. **Metric View `joins`** — the relationships needed to serve one semantic model's metrics.
   Model-scoped.
3. **Data lineage** — auto-captured *table- and column-level* flow from actual query/ETL
   execution (source → target). This is the *physical* data flow, not the logical PK/FK model.
   CRC's playbook already requires lineage, so name all three so they aren't confused.

---

## 5. Hierarchies

An ordered drill path inside a dimension:

- **Geography:** City → Province → Country → Region
- **Date:** Day → Fiscal Quarter → Fiscal Year

Hierarchies let a user start at "revenue by Region" and drill into Province, then City — same
numbers, different grain.

---

## 6. Definitions and metrics (the semantic layer proper)

A **metric = an agreed calculation + its business rules, defined once.**

| Metric | Business rule | Formula |
|---|---|---|
| **Total Revenue** | Gross value of all donations | `SUM(donation_amount)` |
| **Net Revenue** | Revenue minus processing fees | `SUM(donation_amount - fee_amount)` |
| **Gift Count** | Number of donations | `COUNT(donation_id)` |
| **Average Gift** | Net revenue per gift | `Net Revenue / Gift Count` |
| **Distinct Donors** | Unique donors | `COUNT(DISTINCT donor_key)` |
| **New Donor Count** | Donors whose first gift falls in the current fiscal year | `COUNT(DISTINCT ...) with a CASE on first_gift_date` |

Governed definitions that must not drift between tools:

- **"Revenue"** = `donation_amount`, gross, before fees (unless you say Net).
- **"This year"** = **fiscal** year from `dim_date`, not calendar.
- **"New donor"** = first-ever gift in the current fiscal year.

---

## 7. Where campaign and donor fit in the semantic layer

A dimension can play two roles, and campaign vs donor illustrate the difference. **Nothing is
automatically required** — include an attribute only if a real question needs it.

**Include an attribute when:**
1. Someone asks a question **grouped or filtered by it** (region, fiscal year, channel, donor_type), OR
2. A **governed metric depends on it** (donor_key + first_gift_date drive donor metrics).

### Campaign — a grouping dimension (Role A: "slice by…")

People ask "revenue **by** campaign / **by** channel", so `campaign_name` and `channel` belong
in the semantic layer as dimensions. Campaign also **unlocks new metrics**: add a
`campaign_cost` column and you can define a governed **Cost per Dollar Raised** / **ROI**.

### Donor — mostly powers metrics (Role B: "count of…", "new…")

You rarely group enterprise reports by individual donor name — it's high-cardinality and PII.
Instead the donor dimension mainly **feeds metrics**:

| Metric | How donor dim is used | Value in our data |
|---|---|---|
| Distinct Donor Count | `COUNT(DISTINCT donor_key)` | 3 |
| New Donor Count | count where `first_gift_date` in current FY | 1 (John Doe) |
| New Donor Revenue | revenue from those new donors | 1,000.00 (gift 1004) |
| Average Gift per Donor | Net Revenue / Distinct Donors | ~614.33 |

The safe *grouping* attribute from the donor dimension is **`donor_type`** (Individual vs
Corporate) — low-cardinality, genuinely asked about.

**Deliberately left out:** `donor_name`, address, email — high cardinality and PII. They stay
in the Gold table for operational lookups. Genie can still answer "who are our top 10 donors?"
by querying the underlying table as a trusted asset, but that's a detail lookup, not an
enterprise metric.

---

## 8. How this becomes a Databricks Metric View

The whole semantic layer becomes one governed spec in Unity Catalog. Define it **once**, and
Genie, AI/BI dashboards, and Power BI all read the same joins, dimensions, and measures.

```sql
CREATE OR REPLACE VIEW ramin_serverless_aws_catalog.red_cross.demo_donation_metrics
WITH METRICS
LANGUAGE YAML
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
  - name: Distinct Donors
    expr: COUNT(DISTINCT source.donor_key)
  - name: New Donor Count
    expr: COUNT(DISTINCT CASE WHEN dnr.first_gift_date >= dt.fiscal_year_start THEN source.donor_key END)
$$;
```

Gotcha worth noting: join aliases (`dt`, `geo`, `camp`, `dnr`) must differ from dimension
names (`Fiscal Year`, `Region`, `Campaign`, `Donor Type`). A name collision makes the engine
try to read the dimension as a struct field and it errors out.

---

## 9. Querying the semantic layer (verified results)

Measures are read with the **`MEASURE()`** function. You never hand-write a SUM, a join, or a
fiscal-year filter — the metric view already knows them. These outputs were confirmed live on
the warehouse.

**Q1 — Net Revenue by Region, FY2027 Q1**

```sql
SELECT Region, MEASURE(`Net Revenue`) AS net_revenue
FROM demo_donation_metrics
WHERE `Fiscal Year` = 'FY2027' AND `Fiscal Quarter` = 'Q1'
GROUP BY Region;
```
| region | net_revenue |
|---|---|
| East | 727.50 |
| West | 97.00 |

**Q2 — Net Revenue + Distinct Donors by Channel, FY2027**

| channel | net_revenue | distinct_donors |
|---|---|---|
| Email | 339.50 | 2 |
| Web | 1,503.50 | 3 |

**Q3 — Org-wide, FY2027**

| distinct_donors | new_donors | net_revenue |
|---|---|---|
| 3 | 1 | 1,843.00 |

**Q4 — Net Revenue by Donor Type**

| donor_type | net_revenue |
|---|---|
| Individual | 1,697.50 |
| Corporate | 145.50 |

### The key teaching point: non-additivity

In Q2, Email shows 2 distinct donors and Web shows 3, but the org-wide total (Q3) is **3, not
5** — Jane gave through both channels. **Distinct counts are non-additive**: you cannot sum
them across rows. This is precisely why such a metric must be defined **once** in the semantic
layer and not re-derived inside each Power BI report. It is the strongest argument for the
"define once, reuse everywhere" model CRC's playbook mandates.

---

## 10. Objects created in `ramin_serverless_aws_catalog.red_cross`

| Object | Type |
|---|---|
| `demo_dim_date` | table (dimension) |
| `demo_dim_donor` | table (dimension) |
| `demo_dim_geography` | table (dimension) |
| `demo_dim_campaign` | table (dimension) |
| `demo_fact_donation` | table (fact) |
| `demo_donation_metrics` | **METRIC_VIEW** (the semantic layer) |

Existing CRC tables (donations, donors, campaigns, beneficiaries, …) were left untouched.

---

## 11. Next steps for the demo

1. **Point Genie at `demo_donation_metrics`** — add it as a trusted asset in a Genie space and
   ask "net fundraising revenue by region this fiscal year" in plain English. Genie uses the
   governed measures/dimensions instead of guessing SQL.
2. **Connect Power BI** to the same Metric View via the SQL Warehouse — same numbers, no
   re-implemented logic (directly satisfies the Playbook's "define once" rule).
3. **Add a `campaign_cost` column** to demo a `Cost per Dollar Raised` / ROI measure.
4. **Swap the demo dimensions for CRC's real Gold tables** when ready.
