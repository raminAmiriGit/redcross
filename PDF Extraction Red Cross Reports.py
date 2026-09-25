# Databricks notebook source
# DBTITLE 1,Title
# MAGIC %md
# MAGIC # PDF Extraction: Red Cross Disaster Reports
# MAGIC
# MAGIC This notebook extracts key information from Red Cross / Red Crescent disaster relief PDF reports using two approaches:
# MAGIC
# MAGIC 1. **Approach 1 — SQL AI Functions**: `ai_parse_document()` → `ai_extract()` — fully SQL-based, no libraries needed
# MAGIC 2. **Approach 2 — FMAPI + Python**: `pypdf` for text extraction + Pure Python with OpenAI SDK + FMAPI (Unity Catalog AI Gateway tracked)
# MAGIC
# MAGIC **Extracted fields:** Report name, Location / Country, People affected, People assisted, Budget

# COMMAND ----------

# DBTITLE 1,Configuration
# ── CONFIGURATION ───────────────────────────────────────────────────────────────────────
# change below to your own username and paths
CATALOG = "ramin_serverless_aws_catalog"
SCHEMA  = "red_cross"

# PDF source directory (workspace path)
PDF_DIR = "/Workspace/Users/ramin.amiri@databricks.com/redcross"
PDF_FILES = [
    "SierraLeone.pdf",
    "MDRBR011ou1.pdf",
    "MDRHT0136m.pdf",
    "typhoon-haiyan-3months-update-2014feb-en.pdf",
]

# ── END CONFIGURATION ───────────────────────────────────────────────────────────────────

# COMMAND ----------

# DBTITLE 1,Approach 1 Header
# MAGIC %md
# MAGIC ---
# MAGIC ## Approach 1 — SQL AI Functions (`ai_parse_document` + `ai_extract`)
# MAGIC
# MAGIC This approach uses Databricks SQL AI functions to:
# MAGIC 1. **Parse** each PDF into structured document elements with `ai_parse_document()`
# MAGIC 2. **Extract** specific fields from the parsed content with `ai_extract()`
# MAGIC
# MAGIC No Python libraries needed — everything runs inside the SQL engine.

# COMMAND ----------

# DBTITLE 1,Step 1: Parse PDFs and Extract Fields
# MAGIC %sql
# MAGIC -- Parse PDFs with ai_parse_document, then extract fields with ai_extract
# MAGIC -- The VARIANT output of ai_parse_document is passed directly into ai_extract (no flattening)
# MAGIC
# MAGIC CREATE OR REPLACE TEMP VIEW ai_extracted_reports AS
# MAGIC WITH parsed AS (
# MAGIC   SELECT
# MAGIC     _metadata.file_name AS file_name,
# MAGIC     ai_parse_document(content, MAP('version', '2.0')) AS parsed_content
# MAGIC   FROM READ_FILES(
# MAGIC     '/Workspace/Users/ramin.amiri@databricks.com/redcross/',
# MAGIC     format => 'binaryFile'
# MAGIC   )
# MAGIC   WHERE _metadata.file_name LIKE '%.pdf'
# MAGIC )
# MAGIC SELECT
# MAGIC   file_name,
# MAGIC   ai_extract(
# MAGIC     parsed_content,
# MAGIC     '{
# MAGIC       "report_name":     {"type": "string", "description": "The official title or name of the disaster relief report"},
# MAGIC       "location":        {"type": "string", "description": "The country or region the report covers or where the disaster occurred"},
# MAGIC       "people_affected": {"type": "string", "description": "The total number of people affected by the disaster or emergency"},
# MAGIC       "people_assisted": {"type": "string", "description": "The total number of people who received assistance or were targeted for assistance"},
# MAGIC       "budget":          {"type": "string", "description": "The total budget, appeal amount, or financial requirement including currency"}
# MAGIC     }',
# MAGIC     MAP(
# MAGIC       'version', '2.1',
# MAGIC       'instructions', 'These are Red Cross and Red Crescent disaster relief operation reports. Extract the key summary statistics from each document. For people_affected and people_assisted, include the number with context (e.g. 1.2 million people). For budget, include the currency and full amount (e.g. CHF 5,432,841). If a field is not found, return null.'
# MAGIC     )
# MAGIC   ) AS extracted
# MAGIC FROM parsed
# MAGIC WHERE is_variant_null(parsed_content:error_status)

# COMMAND ----------

# DBTITLE 1,Step 2: Flatten Results into Readable Table
# MAGIC %sql
# MAGIC -- Flatten the extracted VARIANT into readable columns
# MAGIC SELECT
# MAGIC   file_name,
# MAGIC   extracted:response:report_name:value::STRING     AS report_name,
# MAGIC   extracted:response:location:value::STRING         AS location,
# MAGIC   extracted:response:people_affected:value::STRING  AS people_affected,
# MAGIC   extracted:response:people_assisted:value::STRING  AS people_assisted,
# MAGIC   extracted:response:budget:value::STRING            AS budget
# MAGIC FROM ai_extracted_reports

# COMMAND ----------

# DBTITLE 1,Approach 2 Header
# MAGIC %md
# MAGIC ---
# MAGIC ## Approach 2 — FMAPI + Python (Foundation Model API via AI Gateway)
# MAGIC
# MAGIC This approach uses:
# MAGIC 1. **`pypdf`** to extract raw text from each PDF
# MAGIC 2. **OpenAI-compatible Python SDK** calling FMAPI pay-per-token endpoints
# MAGIC 3. A structured **system prompt** with extraction instructions
# MAGIC 4. All requests are automatically routed through **Unity Catalog AI Gateway** for tracking, rate limiting, and governance
# MAGIC
# MAGIC ### Model Selection
# MAGIC All FMAPI endpoints are tracked by AI Gateway — whether called via `ai_query()`, the OpenAI SDK, or `system.ai` functions. Change `MODEL_ENDPOINT` to switch.
# MAGIC
# MAGIC | Model | Endpoint Name | Notes |
# MAGIC | --- | --- | --- |
# MAGIC | Llama 3.3 70B (Meta) | `databricks-meta-llama-3-3-70b-instruct` | Recommended — open-source, cost-effective |
# MAGIC | Claude 3.5 Sonnet (Anthropic) | `databricks-claude-3-5-sonnet` | Strong extraction quality |
# MAGIC | Mixtral 8x7B (Mistral) | `databricks-mixtral-8x7b-instruct` | Fast, lower cost |

# COMMAND ----------

# DBTITLE 1,Install Dependencies
# MAGIC %pip install pypdf openai --quiet
# MAGIC dbutils.library.restartPython()

# COMMAND ----------

# DBTITLE 1,FMAPI Client Setup & System Prompt
import pypdf
import json
from openai import OpenAI

# ── MODEL CONFIGURATION ───────────────────────────────────────────────────────────
# All FMAPI pay-per-token endpoints are automatically routed through
# Unity Catalog AI Gateway for tracking, rate limiting, and governance —
# whether called via the OpenAI SDK, ai_query(), or system.ai functions.
#
# Change the endpoint name below to switch models:
#   databricks-meta-llama-3-3-70b-instruct    ← Recommended for extraction
#   databricks-claude-3-5-sonnet              ← Anthropic Claude 3.5
#   databricks-mixtral-8x7b-instruct          ← Fast, lower cost

MODEL_ENDPOINT = "databricks-meta-llama-3-3-70b-instruct"

# ── SYSTEM PROMPT ────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are a specialist in extracting structured information from 
disaster relief reports published by the Red Cross and Red Crescent.

Given the full text of a report, extract the following fields and return them 
as a JSON object with exactly these keys:

{
  "report_name": "The official title of the report",
  "location": "The country or region the report is about",
  "people_affected": "The total number of people affected by the disaster",
  "people_assisted": "The total number of people who received or were targeted for assistance",
  "budget": "The total budget, appeal amount, or financial requirement with currency"
}

Rules:
- Be precise and extract exact figures when available.
- For numbers, include context (e.g. '1.2 million people', '200,000 families').
- For budget, always include the currency (e.g. 'CHF 5,432,841', 'USD 10 million').
- If a value is not found in the document, set it to null.
- Return ONLY the JSON object, no additional text or markdown.
"""

# ── PDF PATHS ───────────────────────────────────────────────────────────────────
PDF_DIR = "/Workspace/Users/ramin.amiri@databricks.com/redcross"
PDF_FILES = [
    "SierraLeone.pdf",
    "MDRBR011ou1.pdf",
    "MDRHT0136m.pdf",
    "typhoon-haiyan-3months-update-2014feb-en.pdf",
]

# ── INITIALIZE FMAPI CLIENT (OpenAI-compatible) ───────────────────────────────
token = dbutils.notebook.entry_point.getDbutils().notebook().getContext().apiToken().get()
host  = spark.conf.get("spark.databricks.workspaceUrl")

client = OpenAI(
    api_key=token,
    base_url=f"https://{host}/serving-endpoints"
)

print(f"✅ Model endpoint:  {MODEL_ENDPOINT}")
print(f"✅ Workspace host:  {host}")
print(f"✅ PDFs to process: {len(PDF_FILES)} files")
print(f"✅ All requests routed through Unity Catalog AI Gateway")

# COMMAND ----------

# DBTITLE 1,Extract from PDFs & Display Results
def extract_text_from_pdf(file_path: str) -> str:
    """Extract all text content from a PDF file using pypdf."""
    reader = pypdf.PdfReader(file_path)
    return "\n\n".join(
        page.extract_text() for page in reader.pages if page.extract_text()
    )


def extract_fields_with_fmapi(pdf_text: str, file_name: str) -> dict:
    """Send PDF text to the Foundation Model API and extract structured fields."""
    # Truncate very long documents to fit context window (~60k chars)
    max_chars = 60_000
    if len(pdf_text) > max_chars:
        pdf_text = pdf_text[:max_chars] + "\n\n[... document truncated ...]"

    response = client.chat.completions.create(
        model=MODEL_ENDPOINT,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": f"Extract the requested information from this Red Cross report:\n\n{pdf_text}"},
        ],
        max_tokens=1024,
        temperature=0.0,
    )

    raw_answer = response.choices[0].message.content.strip()

    # Handle markdown code fences in response
    if raw_answer.startswith("```"):
        raw_answer = raw_answer.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    try:
        result = json.loads(raw_answer)
    except json.JSONDecodeError:
        result = {
            "report_name": None, "location": None,
            "people_affected": None, "people_assisted": None,
            "budget": None, "_raw_response": raw_answer
        }

    result["file_name"]  = file_name
    result["model_used"] = MODEL_ENDPOINT
    return result


# ── RUN EXTRACTION ───────────────────────────────────────────────────────────────
fmapi_results = []

for pdf_file in PDF_FILES:
    file_path = f"{PDF_DIR}/{pdf_file}"
    print(f"\n{'='*70}")
    print(f"Processing: {pdf_file}")
    print(f"{'='*70}")

    try:
        pdf_text = extract_text_from_pdf(file_path)
        num_pages = len(pypdf.PdfReader(file_path).pages)
        print(f"  Extracted {len(pdf_text):,} characters ({num_pages} pages)")

        result = extract_fields_with_fmapi(pdf_text, pdf_file)
        fmapi_results.append(result)

        print(f"  Report Name:     {result.get('report_name', 'N/A')}")
        print(f"  Location:        {result.get('location', 'N/A')}")
        print(f"  People Affected: {result.get('people_affected', 'N/A')}")
        print(f"  People Assisted: {result.get('people_assisted', 'N/A')}")
        print(f"  Budget:          {result.get('budget', 'N/A')}")
    except Exception as e:
        print(f"  ERROR: {e}")
        fmapi_results.append({
            "file_name": pdf_file, "model_used": MODEL_ENDPOINT,
            "report_name": None, "location": None,
            "people_affected": None, "people_assisted": None,
            "budget": None, "_error": str(e)
        })

print(f"\n\n✅ Completed extraction for {len(fmapi_results)} files.")

# ── DISPLAY AS TABLE ─────────────────────────────────────────────────────────────
from pyspark.sql import Row

rows = [
    Row(
        file_name=r.get("file_name"),
        model_used=r.get("model_used"),
        report_name=r.get("report_name"),
        location=r.get("location"),
        people_affected=r.get("people_affected"),
        people_assisted=r.get("people_assisted"),
        budget=r.get("budget"),
    )
    for r in fmapi_results
]

fmapi_df = spark.createDataFrame(rows)
display(fmapi_df)

# COMMAND ----------

# DBTITLE 1,Comparison Summary
# MAGIC %md
# MAGIC ---
# MAGIC ## Summary & Comparison
# MAGIC
# MAGIC | Feature | Approach 1: AI Functions | Approach 2: FMAPI + Python |
# MAGIC | --- | --- | --- |
# MAGIC | **Language** | Pure SQL | Pure Python (OpenAI SDK) |
# MAGIC | **PDF Parsing** | Built-in `ai_parse_document` | `pypdf` library |
# MAGIC | **Field Extraction** | `ai_extract` with typed schema | LLM with structured system prompt |
# MAGIC | **Model Control** | Managed by Databricks | Any FMAPI endpoint (OpenAI SDK, all AI Gateway tracked) |
# MAGIC | **Best For** | SQL-native workflows, batch pipelines | Custom prompts, multi-model comparison, complex extraction logic |
# MAGIC | **Governance** | Automatic via AI functions | AI Gateway tracking + rate limiting |  
# MAGIC | **Pros** | Easy to use, scalable and no configuration and fine tuning is needed | Customizable both with model and pipeline for accuracy and latency |  
# MAGIC | **Cons** | It will use Databricks model and price is based on the size of the PDF. No option to use less expensive model | Fine tunining requires development and maintainance |

# COMMAND ----------


