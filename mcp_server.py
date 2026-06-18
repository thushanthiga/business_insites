"""
MySQL MCP Server - Exposes database schema and query capabilities
"""

import asyncio
import json
import logging
import os
from typing import Any

import mysql.connector
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ─── Config from env ──────────────────────────────────────────────────────────
DB_CONFIG = {
    "host":     os.getenv("DB_HOST", "localhost"),
    "port":     int(os.getenv("DB_PORT", 3306)),
    "user":     os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", ""),
}
TABLE_PREFIX = os.getenv("TABLE_PREFIX", "ana_")

# ─── Helpers ──────────────────────────────────────────────────────────────────

def get_connection():
    return mysql.connector.connect(**DB_CONFIG)


def run_query(sql: str, params=None) -> list[dict]:
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(sql, params or [])
        rows = cursor.fetchall()
        # convert non-serialisable types
        clean = []
        for row in rows:
            clean.append({
                k: (str(v) if not isinstance(v, (int, float, str, bool, type(None))) else v)
                for k, v in row.items()
            })
        return clean
    finally:
        conn.close()


# ─── MCP Server ───────────────────────────────────────────────────────────────

server = Server("mysql-bizinsights")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="list_tables",
            description=(
                f"List all analysis tables (prefix '{TABLE_PREFIX}') in the database "
                "with their column names and types."
            ),
            inputSchema={"type": "object", "properties": {}, "required": []},
        ),
        Tool(
            name="describe_table",
            description="Return column details and a sample of rows for one table.",
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "Exact table name to describe",
                    }
                },
                "required": ["table_name"],
            },
        ),
        Tool(
            name="run_select_query",
            description=(
                "Execute a read-only SELECT query against the database and return results as JSON. "
                "Only SELECT statements are permitted."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "A safe SELECT SQL query",
                    }
                },
                "required": ["query"],
            },
        ),
        Tool(
            name="get_table_stats",
            description="Return row count and basic numeric stats (MIN, MAX, AVG) for all numeric columns in a table.",
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "Exact table name",
                    }
                },
                "required": ["table_name"],
            },
        ),
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict[str, Any]) -> list[TextContent]:

    # ── list_tables ────────────────────────────────────────────────────────────
    if name == "list_tables":
        rows = run_query(
            "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE, COLUMN_KEY "
            "FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME LIKE %s "
            "ORDER BY TABLE_NAME, ORDINAL_POSITION",
            [DB_CONFIG["database"], f"{TABLE_PREFIX}%"],
        )
        # group by table
        tables: dict[str, list] = {}
        for r in rows:
            t = r["TABLE_NAME"]
            tables.setdefault(t, []).append(
                {"column": r["COLUMN_NAME"], "type": r["DATA_TYPE"], "key": r["COLUMN_KEY"]}
            )
        result = [{"table": t, "columns": cols} for t, cols in tables.items()]
        return [TextContent(type="text", text=json.dumps(result, indent=2))]

    # ── describe_table ─────────────────────────────────────────────────────────
    elif name == "describe_table":
        table = arguments["table_name"]
        if not table.startswith(TABLE_PREFIX):
            return [TextContent(type="text", text=f"Error: table must start with '{TABLE_PREFIX}'")]
        cols = run_query(
            "SELECT COLUMN_NAME, DATA_TYPE, IS_NULLABLE, COLUMN_DEFAULT, COLUMN_KEY "
            "FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
            "ORDER BY ORDINAL_POSITION",
            [DB_CONFIG["database"], table],
        )
        sample = run_query(f"SELECT * FROM `{table}` LIMIT 5")
        return [TextContent(type="text", text=json.dumps({"columns": cols, "sample_rows": sample}, indent=2))]

    # ── run_select_query ───────────────────────────────────────────────────────
    elif name == "run_select_query":
        query = arguments["query"].strip()
        if not query.upper().startswith("SELECT"):
            return [TextContent(type="text", text="Error: only SELECT queries are allowed.")]
        rows = run_query(query)
        return [TextContent(type="text", text=json.dumps(rows, indent=2))]

    # ── get_table_stats ────────────────────────────────────────────────────────
    elif name == "get_table_stats":
        table = arguments["table_name"]
        if not table.startswith(TABLE_PREFIX):
            return [TextContent(type="text", text=f"Error: table must start with '{TABLE_PREFIX}'")]
        count = run_query(f"SELECT COUNT(*) as total FROM `{table}`")
        num_cols = run_query(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
            "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
            "AND DATA_TYPE IN ('int','bigint','float','double','decimal')",
            [DB_CONFIG["database"], table],
        )
        stats = {"row_count": count[0]["total"], "column_stats": {}}
        for col_row in num_cols:
            col = col_row["COLUMN_NAME"]
            s = run_query(
                f"SELECT MIN(`{col}`) as min_val, MAX(`{col}`) as max_val, "
                f"AVG(`{col}`) as avg_val, SUM(`{col}`) as sum_val FROM `{table}`"
            )
            stats["column_stats"][col] = s[0] if s else {}
        return [TextContent(type="text", text=json.dumps(stats, indent=2))]

    return [TextContent(type="text", text=f"Unknown tool: {name}")]


async def main():
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
