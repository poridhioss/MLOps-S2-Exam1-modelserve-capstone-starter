# ModelServe

Production ML serving platform for credit card fraud detection. Built with FastAPI, MLflow, Feast, Redis, Prometheus, Grafana, Docker, Pulumi, and GitHub Actions.

**MLOps with Cloud Season 2 — Capstone Project** (Poridhi.io)

---

## Quick Start

```bash
# 1. Clone and enter the repo
ssh-keygen -t ed25519 -C "anol.mahi@gmail.com"
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
git config --global user.email "anol.mahi@gmail.com"
git config --global user.name "Mahi"
## After this will add the key to github 
git clone git@github.com:mahi-anol/MLOps-S2-Exam1-modelserve-capstone-starter.git
cd MLOps-S2-Exam1-modelserve-capstone-starter

# 2. Run the full bootstrap
chmod +x scripts/bootstrap.sh
./scripts/bootstrap.sh
```

This installs dependencies, runs the DVC pipeline, trains the model, sets up Feast, and starts all Docker services.

---

## Architecture

```
Kaggle Dataset → DVC Pipeline → MLflow + Feast → FastAPI → Prometheus → Grafana
```

All services run on a single EC2 instance via Docker Compose (Option A topology). See `docs/ARCHITECTURE.md` for ADRs, runbook, and design rationale.

---

## API Endpoints

| Endpoint | Method | Description |
|---|---|---|
| `/health` | GET | Health check with model version |
| `/predict` | POST | Predict fraud for `{"entity_id": <cc_num>}` |
| `/predict/{entity_id}?explain=true` | GET | Predict with feature values |
| `/metrics` | GET | Prometheus metrics |

### Example

```bash
# Health
curl http://localhost:8000/health

# Predict
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"entity_id": 2703186189652095}'

# Explain
curl "http://localhost:8000/predict/2703186189652095?explain=true"
```

---

## Services

| Service | Port | URL |
|---|---|---|
| FastAPI | 8000 | http://localhost:8000 |
| MLflow | 5000 | http://localhost:5000 |
| Prometheus | 9090 | http://localhost:9090 |
| Grafana | 3000 | http://localhost:3000 |
| Postgres | 5432 | internal |
| Redis | 6379 | internal |

---

## DVC Pipeline

```bash
dvc repro  # runs all stages
```

Stages: `data_ingestion` → `data_preprocessing` → `feature_engineering` → `feast_preprocess` → `model_training`

---

## Project Structure

```
modelserve/
├── app/                        # FastAPI inference service
│   ├── main.py                 # Endpoints (health, predict, metrics)
│   ├── schemas.py              # Pydantic models
│   ├── model_loader.py         # MLflow model loading
│   ├── feature_client.py       # Feast SDK wrapper
│   ├── metrics.py              # Prometheus metrics
│   └── tests/                  # pytest suite
├── src/Pipelines/              # DVC pipeline stages
│   ├── Data_Ingestion/
│   ├── Data_Preprocessing/
│   ├── Feature_Engineering/
│   ├── Feature_Store/          # feast_preprocess.py
│   └── Model_Training/
├── feast_repo/                 # Feast config + feature definitions
├── training/                   # train.py entrypoint + artifacts
├── infrastructure/             # Pulumi IaC (VPC, EC2, ECR, S3)
├── monitoring/                 # Prometheus + Grafana config
├── scripts/                    # bootstrap.sh, materialize_features.py
├── docs/                       # ARCHITECTURE.md, GRAFANA_SETUP.md
├── .github/workflows/          # CI/CD pipeline
├── docker-compose.yml          # Full local stack
├── Dockerfile                  # Multi-stage API image
├── dvc.yaml                    # Pipeline definition
├── params.yaml                 # All pipeline parameters
└── requirements.txt            # Python dependencies
```

---

## Infrastructure (Pulumi)

```bash
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"
unzip awscliv2.zip
sudo ./aws/install

aws configure
#### ENter credentials

curl -fsSL https://get.pulumi.com | sh

cd infrastructure
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
pulumi login --local

pulumi stack init dev
ssh-keygen -t rsa -b 4096 -f ~/.ssh/modelserve-key
pulumi config set publicKey "$(cat ~/.ssh/modelserve-key.pub)"
pulumi config set aws:region ap-southeast-1
pulumi up
```

Provisions: VPC, public subnet, security group, EC2 (t3.medium), Elastic IP, ECR repository, S3 bucket, IAM role.

**Teardown:** `pulumi destroy -y` (do this at the end of each session to avoid charges).

---

## CI/CD (GitHub Actions)

Triggered on push to `main`. Three jobs: test → build-and-push → deploy.

Required GitHub Secrets:

| Secret | Description |
|---|---|
| `AWS_ACCESS_KEY_ID` | IAM credentials |
| `AWS_SECRET_ACCESS_KEY` | IAM credentials |
| `AWS_REGION` | e.g. `ap-southeast-1` |
| `EC2_HOST` | Elastic IP from Pulumi output |
| `EC2_SSH_KEY` | Private SSH key (PEM) |
| `ECR_REPO_URL` | ECR URL from Pulumi output |

---

## Tests

```bash
pytest app/tests/ -v
```

Tests use mocked MLflow and Feast — no infrastructure needed.

---

## Environment Variables

See `.env.example` for the full list. Key variables:

| Variable | Default | Description |
|---|---|---|
| `MLFLOW_TRACKING_URI` | `http://mlflow:5000` | MLflow server URL |
| `MLFLOW_MODEL_NAME` | `fraud-detection-model` | Registered model name |
| `REDIS_HOST` | `redis` | Redis host for Feast |
| `FEAST_REPO_PATH` | `feast_repo` | Path to Feast repo |

---

## Documentation

- `docs/ARCHITECTURE.md` — ADRs, system design, runbook, known limitations
- `docs/GRAFANA_SETUP.md` — Step-by-step Grafana dashboard creation guide
