"""
BizInsights Web Application
Flask app that connects to the MCP server and uses OpenAI to answer business questions.
"""

import json
import logging
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

# ── Load .env FIRST before anything else reads environment variables ──────────
from dotenv import load_dotenv
# Look for .env in the same directory as this script
_env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=_env_path, override=True)

import mysql.connector
from flask import Flask, jsonify, render_template, request
from openai import OpenAI

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# ─── Config ───────────────────────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", 3306)),
    "user":     os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", ""),
}
TABLE_PREFIX = os.getenv("TABLE_PREFIX", "ana_")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()

# Debug: confirm key loaded (shows first 10 chars only)
if OPENAI_API_KEY:
    logger.info(f"OpenAI key loaded OK: {OPENAI_API_KEY[:12]}...")
else:
    logger.error("OPENAI_API_KEY is empty! Check your .env file location and format.")
    raise RuntimeError(
        f"OPENAI_API_KEY not found. .env path checked: {_env_path}\n"
        "Ensure .env is in the same folder as app.py with line: OPENAI_API_KEY=sk-proj-..."
    )

openai_client = OpenAI(api_key=OPENAI_API_KEY)

# ─── DB Helpers ───────────────────────────────────────────────────────────────

def db_connect():
    return mysql.connector.connect(**DB_CONFIG)


def safe_query(sql: str, params=None) -> list[dict]:
    conn = db_connect()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params or [])
        rows = cur.fetchall()
        clean = []
        for row in rows:
            clean.append({
                k: (str(v) if not isinstance(v, (int, float, str, bool, type(None))) else v)
                for k, v in row.items()
            })
        return clean
    finally:
        conn.close()


def get_schema() -> dict:
    """Return full schema of ana_ tables as dict."""
    rows = safe_query(
        "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE "
        "FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME LIKE %s "
        "ORDER BY TABLE_NAME, ORDINAL_POSITION",
        [DB_CONFIG["database"], f"{TABLE_PREFIX}%"],
    )
    schema: dict = {}
    for r in rows:
        t = r["TABLE_NAME"]
        schema.setdefault(t, []).append(f"{r['COLUMN_NAME']} ({r['DATA_TYPE']})")
    return schema


# ─── AI Engine ────────────────────────────────────────────────────────────────

# ── Prompt 1: decide intent ───────────────────────────────────────────────────
INTENT_PROMPT = """You are BizInsights AI — a business analyst assistant for non-technical owners.

You will receive a user question. Decide which of these THREE response modes fits best:

1. "direct"  — The question is general knowledge, a definition, advice, how-to, greeting,
               or anything that does NOT require querying the database.
               Examples: "what is gross margin?", "hi", "how do I read a bar chart?",
               "what does revenue mean?", "give me tips to improve sales"

2. "query"   — The question asks about actual business data and NEEDS a SQL query.
               Examples: "what were total sales last month?", "which product sold the most?",
               "how many customers do we have?"

3. "hybrid"  — The question needs BOTH: query the data AND explain/interpret it with
               general business knowledge.
               Examples: "is our churn rate good?", "are these sales numbers healthy?",
               "what should I do about low revenue in region X?"

Return ONLY a JSON object:
{
  "mode": "direct" | "query" | "hybrid",
  "reason": "<one sentence why>"
}
"""

# ── Prompt 2: direct answer ───────────────────────────────────────────────────
DIRECT_PROMPT = """You are BizInsights AI — a friendly business advisor for non-technical owners.
Answer the user's question clearly and helpfully in plain English.
Be concise but complete. Use simple language, avoid jargon.
If relevant, give practical tips or examples.
Return ONLY a JSON object:
{
  "answer": "<your full answer in plain English, markdown allowed>",
  "title": "<short friendly title for this answer>"
}
"""

# ── Prompt 3: query answer ────────────────────────────────────────────────────
QUERY_PROMPT = """You are BizInsights AI — a business analyst for non-technical owners.

Database schema (tables start with '{prefix}'):
{schema}

The user wants data from the database. Your job:
1. Write a correct SELECT SQL query.
2. Explain what it shows in plain English.
3. Choose the best visualization.

Return ONLY a JSON object:
{{
  "sql": "<SELECT query only — no INSERT/UPDATE/DELETE>",
  "explanation": "<plain-English explanation of what this data shows>",
  "chart_type": "<bar | line | pie | table | number>",
  "x_column": "<column for X axis / label>",
  "y_column": "<column for Y axis / numeric value>",
  "title": "<short friendly title>"
}}

Rules:
- Only SELECT. Never INSERT, UPDATE, DELETE, DROP.
- Use exact column names from schema above.
- chart_type = "number" for a single KPI value.
- chart_type = "table" for multi-column results with no clear chart.
- x_column and y_column must exist in the SELECT result.
"""

# ── Prompt 4: hybrid answer ───────────────────────────────────────────────────
HYBRID_PROMPT = """You are BizInsights AI — a business analyst for non-technical owners.

Database schema (tables start with '{prefix}'):
{schema}

The user wants data AND business interpretation. Your job:
1. Write a SELECT SQL query to get the relevant data.
2. After seeing the data, you will provide business interpretation.
   For now, write the query and a template explanation.

Return ONLY a JSON object:
{{
  "sql": "<SELECT query>",
  "explanation": "<explanation of what the data shows AND initial business interpretation/advice>",
  "chart_type": "<bar | line | pie | table | number>",
  "x_column": "<column for X axis>",
  "y_column": "<column for Y axis>",
  "title": "<short friendly title>",
  "business_context": "<general business advice related to this metric, independent of the actual numbers>"
}}
"""


def detect_intent(question: str) -> dict:
    """Ask AI to classify the question intent."""
    response = openai_client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": INTENT_PROMPT},
            {"role": "user", "content": question},
        ],
        temperature=0,
        max_tokens=150,
        response_format={"type": "json_object"},
    )
    return json.loads(response.choices[0].message.content)


def ai_direct_answer(question: str) -> dict:
    """Answer without touching the database."""
    response = openai_client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": DIRECT_PROMPT},
            {"role": "user", "content": question},
        ],
        temperature=0.4,
        max_tokens=800,
        response_format={"type": "json_object"},
    )
    return json.loads(response.choices[0].message.content)


def ai_query_answer(question: str, hybrid: bool = False) -> dict:
    """Generate SQL query + metadata."""
    schema = get_schema()
    schema_text = "\n".join(
        f"  {table}: {', '.join(cols)}" for table, cols in schema.items()
    )
    prompt_template = HYBRID_PROMPT if hybrid else QUERY_PROMPT
    prompt = prompt_template.format(prefix=TABLE_PREFIX, schema=schema_text)

    response = openai_client.chat.completions.create(
        model="gpt-4o",
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": question},
        ],
        temperature=0.1,
        max_tokens=900,
        response_format={"type": "json_object"},
    )
    return json.loads(response.choices[0].message.content)


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/schema")
def api_schema():
    try:
        schema = get_schema()
        return jsonify({"ok": True, "schema": schema})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/tables")
def api_tables():
    try:
        rows = safe_query(
            "SELECT TABLE_NAME, TABLE_ROWS "
            "FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA=%s AND TABLE_NAME LIKE %s",
            [DB_CONFIG["database"], f"{TABLE_PREFIX}%"],
        )
        return jsonify({"ok": True, "tables": rows})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/ask", methods=["POST"])
def api_ask():
    body = request.get_json(force=True)
    question = (body.get("question") or "").strip()
    if not question:
        return jsonify({"ok": False, "error": "No question provided"}), 400

    try:
        # ── Step 1: Classify intent ──────────────────────────────────────────
        intent = detect_intent(question)
        mode = intent.get("mode", "query")   # direct | query | hybrid
        logger.info(f"Intent: {mode} — {intent.get('reason','')}")

        # ── Step 2a: Direct answer (no DB needed) ────────────────────────────
        if mode == "direct":
            result = ai_direct_answer(question)
            return jsonify({
                "ok": True,
                "mode": "direct",
                "question": question,
                "title": result.get("title", question),
                "answer": result.get("answer", ""),
                "timestamp": datetime.now().isoformat(),
            })

        # ── Step 2b: Query or Hybrid (needs DB) ──────────────────────────────
        is_hybrid = (mode == "hybrid")
        ai_result = ai_query_answer(question, hybrid=is_hybrid)
        sql = ai_result.get("sql", "").strip()

        if not sql.upper().startswith("SELECT"):
            return jsonify({"ok": False, "error": "AI returned a non-SELECT query — blocked for safety."}), 400

        # ── Step 3: Run query ─────────────────────────────────────────────────
        data = safe_query(sql)

        # ── Step 4: For hybrid, enrich explanation with actual data summary ───
        explanation = ai_result.get("explanation", "")
        business_context = ai_result.get("business_context", "")
        if is_hybrid and data and business_context:
            explanation = explanation + "\n\n💡 **Business context:** " + business_context

        return jsonify({
            "ok": True,
            "mode": mode,
            "question": question,
            "sql": sql,
            "explanation": explanation,
            "chart_type": ai_result.get("chart_type", "table"),
            "x_column": ai_result.get("x_column", ""),
            "y_column": ai_result.get("y_column", ""),
            "title": ai_result.get("title", question),
            "data": data,
            "row_count": len(data),
            "timestamp": datetime.now().isoformat(),
        })

    except json.JSONDecodeError as e:
        return jsonify({"ok": False, "error": f"AI returned invalid JSON: {e}"}), 500
    except mysql.connector.Error as e:
        return jsonify({"ok": False, "error": f"Database error: {e}"}), 500
    except Exception as e:
        logger.exception("Unexpected error in /api/ask")
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/quick_stats")
def api_quick_stats():
    """Return high-level stats for the dashboard overview cards."""
    try:
        schema = get_schema()
        stats = []
        for table in schema:
            rows = safe_query(f"SELECT COUNT(*) as cnt FROM `{table}`")
            stats.append({"table": table, "rows": rows[0]["cnt"] if rows else 0})
        return jsonify({"ok": True, "stats": stats})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/health")
def health():
    db_ok = False
    try:
        safe_query("SELECT 1")
        db_ok = True
    except Exception:
        pass
    ai_ok = bool(OPENAI_API_KEY)
    return jsonify({"db": db_ok, "ai": ai_ok, "status": "ok" if (db_ok and ai_ok) else "degraded"})


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    logger.info(f"Starting BizInsights on port {port}")
    app.run(host="0.0.0.0", port=port, debug=debug)
