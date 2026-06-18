# ⚡ BizInsights — AI-Powered Business Knowledge Portal

A ready-to-run web application that lets **non-technical business owners** ask plain English questions about their MySQL `ana_*` database and get instant answers as charts, tables, or KPI numbers.

---

## 🗂️ Project Structure

```
bizinsights/
├── app.py              ← Flask web server (main entry point)
├── mcp_server.py       ← MCP server exposing DB tools
├── templates/
│   └── index.html      ← Beautiful frontend UI
├── requirements.txt    ← Python dependencies
├── .env.example        ← Config template
├── mcp_config.json     ← MCP server config (for Claude Desktop etc.)
└── start.sh            ← One-click startup script
```

---

## 🚀 Quick Start (5 minutes)

### 1. Prerequisites
- Python 3.10+
- MySQL server running with your `ana_*` tables
- OpenAI API key (GPT-4o access recommended)

### 2. Configure

```bash
cp .env.example .env
nano .env          # Fill in your DB credentials and OpenAI key
```

Your `.env` should look like:

```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=mysecretpassword
DB_NAME=my_analysis_db
TABLE_PREFIX=ana_
OPENAI_API_KEY=sk-...
PORT=5000
```

### 3. Install & Run

```bash
pip install -r requirements.txt
python app.py
```

Or use the startup script:

```bash
chmod +x start.sh
./start.sh
```

### 4. Open the portal

Visit **http://localhost:5000** in your browser.

---

## 🖥️ How It Works

```
User asks question (plain English)
        ↓
Flask app sends question + DB schema to OpenAI GPT-4o
        ↓
AI generates a SELECT SQL query + explanation + chart type
        ↓
Flask runs the query against MySQL
        ↓
Result displayed as: Chart / Table / KPI number
```

### Safety
- **Only SELECT queries** are ever executed. INSERT/UPDATE/DELETE/DROP are blocked at two levels.
- The AI is instructed to use only the detected `ana_*` tables.

---

## 🛠️ MCP Server (Optional — for Claude Desktop)

The `mcp_server.py` exposes 4 tools:
| Tool | Description |
|------|-------------|
| `list_tables` | Lists all `ana_*` tables with columns |
| `describe_table` | Shows columns + 5 sample rows |
| `run_select_query` | Runs any SELECT query |
| `get_table_stats` | Row counts + numeric stats |

To use with Claude Desktop, add `mcp_config.json` content to your Claude Desktop config and update the credentials.

---

## 📊 Supported Visualizations

| AI Response | What You See |
|-------------|-------------|
| `chart_type: bar` | Bar chart |
| `chart_type: line` | Line chart with fill |
| `chart_type: pie` | Pie/donut chart |
| `chart_type: number` | Big KPI number |
| `chart_type: table` | Sortable data table |

All results also show:
- **Table view** — raw data in a table
- **Insight view** — plain English explanation + the SQL used

---

## 🔧 Customization

- **Change table prefix**: Set `TABLE_PREFIX=myprefix_` in `.env`
- **Use a different AI model**: Edit `model="gpt-4o"` in `app.py`
- **Change port**: Set `PORT=8080` in `.env`
- **Add authentication**: Wrap Flask routes with Flask-Login

---

## ❓ Example Questions to Ask

- *What are the total sales for each product category?*
- *How many new customers signed up this month?*
- *Show me revenue trends over the last 6 months*
- *Which region has the highest order value?*
- *What is the average order amount?*

---

## 🆘 Troubleshooting

| Problem | Fix |
|---------|-----|
| `DB Error` status indicator | Check DB credentials in `.env` |
| `AI Error` status indicator | Check `OPENAI_API_KEY` in `.env` |
| "No analysis tables found" | Verify your tables start with `TABLE_PREFIX` |
| AI returns wrong columns | Ask a more specific question or check schema panel |
