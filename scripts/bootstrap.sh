#!/bin/bash
# ============================================================================
# ModelServe — Session Bootstrap Script
# ============================================================================
# Run this on a fresh EC2 instance after cloning the repo.
# It installs Python dependencies and starts the full stack.
#
# Usage:
#   chmod +x scripts/bootstrap.sh
#   ./scripts/bootstrap.sh
# ============================================================================

set -euo pipefail

echo "=== ModelServe Bootstrap ==="

# --- Step 1: Install Python + pip ---
echo "[1/7] Installing Python dependencies..."
sudo apt-get update -y
sudo apt-get install -y python3-pip python3-venv
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install dvc kagglehub pyarrow

# --- Step 2: Copy .env ---
echo "[2/7] Setting up environment..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from .env.example — edit with your values!"
fi

# --- Step 3: Start infrastructure services ---
echo "[3/7] Starting Postgres, Redis, MLflow..."
docker compose build mlflow
docker compose up -d postgres redis mlflow
echo "Waiting for services to be healthy..."
sleep 15

# --- Step 4: Run DVC pipeline ---
echo "[4/7] Running DVC pipeline (ingestion → preprocessing → features → feast_preprocess → training)..."
export MLFLOW_TRACKING_URI=http://localhost:5000
dvc init -f --no-scm
dvc repro

# --- Step 5: Feast apply + materialize ---
echo "[5/7] Setting up Feast feature store..."

# Use localhost for materialization (running from host machine)
sed -i 's/redis:6379/localhost:6379/' feast_repo/feature_store.yaml
cd feast_repo
feast apply
cd ..
python scripts/materialize_features.py

# Switch back to redis:6379 for Docker containers
sed -i 's/localhost:6379/redis:6379/' feast_repo/feature_store.yaml

# --- Step 6: Build and start API ---
echo "[6/7] Building and starting API service..."
docker compose up -d --build api

# --- Step 7: Start monitoring ---
echo "[7/7] Starting Prometheus and Grafana..."
docker compose up -d prometheus grafana

echo ""
echo "=== Bootstrap Complete ==="
echo ""
echo "Services:"
echo "  FastAPI:     http://localhost:8000/health"
echo "  MLflow:      http://localhost:5000"
echo "  Prometheus:  http://localhost:9090"
echo "  Grafana:     http://localhost:3000  (admin/admin)"
echo ""
echo "Test prediction:"
echo "  curl -X POST http://localhost:8000/predict -H 'Content-Type: application/json' -d @training/sample_request.json"
echo ""
echo "Next steps:"
echo "  1. Check API health: curl http://localhost:8000/health"
echo "  2. Create Grafana dashboards manually (see docs/GRAFANA_SETUP.md)"
echo "  3. Uncomment alert rules in monitoring/prometheus/alerts.yml"
echo "  4. Run tests: pytest app/tests/ -v"
