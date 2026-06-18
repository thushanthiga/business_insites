#!/usr/bin/env bash
# start.sh — launch BizInsights
set -e

if [ ! -f .env ]; then
  echo "⚠️  .env not found — copying from .env.example"
  cp .env.example .env
  echo "✏️  Edit .env with your credentials, then re-run this script."
  exit 1
fi

# Load .env
export $(grep -v '^#' .env | xargs)

echo "🔍 Installing dependencies..."
pip install -q -r requirements.txt

echo "🚀 Starting BizInsights on http://localhost:${PORT:-5000}"
python app.py
