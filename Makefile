# SpendGuard developer commands. Run `make help` to list them.
# Recipes must be indented with a tab, not spaces.

COMPOSE := docker compose
PYTHON  ?= python3
DEMO_COUNT ?= 2000
# The live stream starts here (the generator's default start). History is before it.
LIVE_START := 2026-11-01

.DEFAULT_GOAL := help
.PHONY: help env setup up up-full up-pipelines down reset ps logs lint fmt test test-unit test-dags demo history pipeline check-warehouse reconcile data-dictionary up-telemetry check-telemetry up-bi check-bi superset-build excel-report tableau-extract test-go test-alerts compose-check train merchants dmaic assistant-eval assistant-scripts ask web-install web-test web-build web-dev check-web lambda-zip tf-check tf-scan tf-plan

help: ## List available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-14s %s\n", $$1, $$2}'

env: ## Create .env from .env.example, or add settings that later phases introduced
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example")
	@awk -F= '/^[A-Z_]+=/ {print $$1}' .env.example | while read key; do \
		grep -q "^$$key=" .env || (grep "^$$key=" .env.example >> .env && echo "Added $$key to .env"); \
	done

setup: env ## Install dev tools and git hooks
	$(PYTHON) -m pip install -r requirements-dev.txt
	pre-commit install

up: env ## Build and start the core stack, wait until it is healthy
	$(COMPOSE) up -d --build --wait

up-pipelines: env ## Start the core stack plus Airflow (UI at http://localhost:8081)
	$(COMPOSE) --profile pipelines up -d --build --wait

up-telemetry: env ## Core stack plus collector, Prometheus (:9090), and Grafana (:3000)
	$(COMPOSE) --profile telemetry up -d --build --wait

up-full: env ## Start every service, including optional profiles
	$(COMPOSE) --profile full up -d --wait

down: ## Stop all services (keeps data volumes)
	$(COMPOSE) --profile full down

reset: ## Stop all services and delete data volumes
	$(COMPOSE) --profile full down -v

ps: ## Show service status
	$(COMPOSE) --profile full ps

logs: ## Follow logs for all services
	$(COMPOSE) logs -f

lint: ## Run ruff and black in check mode
	ruff check .
	black --check .

fmt: ## Auto-fix lint issues and format code
	ruff check --fix .
	black .

test: ## Run all Python tests (db and integration tests skip if the stack is down)
	$(PYTHON) -m pytest

test-unit: ## Run only tests that need no running services
	$(PYTHON) -m pytest -m "not db and not integration"

test-dags: ## Run Airflow DAG integrity tests inside the Airflow image
	$(COMPOSE) --profile pipelines run --rm --no-deps --entrypoint /bin/bash airflow-scheduler \
		-c "cd /opt/airflow && python -m pytest tests/test_dags.py -q -p no:cacheprovider"

pipeline: env ## Run ingest and dbt build once (same steps as the Airflow DAGs)
	$(COMPOSE) --profile pipelines build airflow-init
	$(COMPOSE) --profile pipelines run --rm --no-deps --entrypoint /bin/bash -e LOADER_SAFETY_LAG_SECONDS=0 airflow-scheduler \
		-c "python -m spendguard_loader && cd /opt/spendguard/dbt && /opt/dbt-venv/bin/dbt build --profiles-dir ."

check-warehouse: ## Assert the warehouse has no duplicates and marts match raw data
	@set -a; . ./.env; set +a; \
	$(COMPOSE) exec -T postgres psql -q -U $$POSTGRES_USER -d $$WAREHOUSE_DB -f - < scripts/check_warehouse.sql

reconcile: ## Compare legacy SQL with dbt rewrites, write docs/reports/reconciliation_report.md
	@set -a; . ./.env; set +a; PYTHONPATH=pipelines/reconcile $(PYTHON) -m spendguard_reconcile

data-dictionary: ## Regenerate docs/data_dictionary.md, fail if a warehouse column has no description
	@set -a; . ./.env; set +a; $(PYTHON) scripts/data_dictionary.py

up-bi: env ## Core stack plus Superset at http://localhost:8088 (imports the operations dashboard)
	$(COMPOSE) --profile bi up -d --build --wait

superset-build: ## Rebuild the Superset dashboard from build_dashboard.py and export it to dashboards/superset/export
	@set -a; . ./.env; set +a; $(PYTHON) dashboards/superset/build_dashboard.py

check-bi: ## Assert Superset serves the dashboard, its datasets have rows, and bi_reader cannot read PII
	@set -a; . ./.env; set +a; $(PYTHON) scripts/check_bi.py

excel-report: ## Build docs/reports/weekly_summary.xlsx from the marts (needs make setup)
	@set -a; . ./.env; set +a; $(PYTHON) dashboards/excel/weekly_report.py

tableau-extract: ## Write the executive dashboard CSVs to dashboards/tableau/extract (needs make setup)
	@set -a; . ./.env; set +a; $(PYTHON) dashboards/tableau/extract.py

check-telemetry: ## Assert Prometheus scrapes every target and every dashboard query runs
	@set -a; . ./.env; set +a; $(PYTHON) scripts/check_telemetry.py

test-go: ## Run Go tests for the metrics collector (in a Go container, no local Go needed)
	docker run --rm -v "$(CURDIR)/services/collector-go:/src" -w /src golang:1.23.4-alpine3.20 go test ./...

test-alerts: ## Validate Prometheus config and run the alert rule unit tests with promtool
	docker run --rm -v "$(CURDIR)/dashboards/prometheus:/etc/prometheus:ro" -w /etc/prometheus \
		--entrypoint promtool prom/prometheus:v2.55.1 check config prometheus.yml
	docker run --rm -v "$(CURDIR)/dashboards/prometheus:/etc/prometheus:ro" -w /etc/prometheus \
		--entrypoint promtool prom/prometheus:v2.55.1 test rules alerts_test.yml

demo: up ## End to end: seed, backfill 61 days of history, stream 2000 live transactions, simulate reviews, load warehouse, build marts
	$(COMPOSE) --profile demo build generator
	$(COMPOSE) run --rm generator seed
	$(MAKE) history
	$(COMPOSE) run --rm generator stream --count $(DEMO_COUNT) --rate 0
	@# The consumer scores each purchase (about 50 ms), so it trails the API.
	@# Wait until every live transaction is written, or the loader copies half a batch.
	@set -a; . ./.env; set +a; bash scripts/wait_for_consumer.sh $(DEMO_COUNT) $(LIVE_START)
	$(COMPOSE) run --rm generator simulate-reviews
	@set -a; . ./.env; set +a; \
	$(COMPOSE) exec -T postgres psql -U $$POSTGRES_USER -d $$APP_DB -f - < scripts/demo_summary.sql
	$(MAKE) pipeline
	$(MAKE) check-warehouse

history: ## Backfill Sept 1 to Oct 31 (about 48,000 transactions) into the app database. Safe to rerun.
	$(COMPOSE) run --rm generator history --out /data/history.jsonl
	$(COMPOSE) run --rm --no-deps migrate python -m spendguard_api.backfill /data/history.jsonl

train: ## Train and evaluate the fraud model from the warehouse, write ml/models and ml/reports
	@set -a; . ./.env; set +a; cd ml && $(PYTHON) -m spendguard_ml train
	@echo "Rebuild the scorer to serve the new model: docker compose up -d --build scorer"

dmaic: ## DMAIC study of review queue time: warehouse SQL plus simulation, writes docs/reports/dmaic_results.json and fills docs/dmaic.md
	@set -a; . ./.env; set +a; PYTHONPATH=analysis:ml:services/generator $(PYTHON) -m spendguard_dmaic

merchants: ## Categorize merchant descriptions with embeddings (needs: pip install -r ml/requirements-nlp.txt)
	@set -a; . ./.env; set +a; cd ml && $(PYTHON) -m spendguard_ml merchants

assistant-eval: ## Run the 37 question eval, write assistant/reports. MODE=live calls the API, ARGS=--record saves it
	@set -a; . ./.env; set +a; cd assistant && \
		ASSISTANT_MODE=$(or $(MODE),$$ASSISTANT_MODE) $(PYTHON) -m spendguard_assistant eval $(ARGS)

assistant-scripts: ## Rebuild the scripted recordings from assistant/eval/scripted.yaml (after make demo)
	@set -a; . ./.env; set +a; cd assistant && $(PYTHON) -m spendguard_assistant scripts

ask: ## Ask the assistant one question: make ask Q="How many cardholders do we have?" [MODE=live]
	@set -a; . ./.env; set +a; cd assistant && \
		ASSISTANT_MODE=$(or $(MODE),$$ASSISTANT_MODE) $(PYTHON) -m spendguard_assistant ask "$(Q)"

web-install: ## Install the portal's exact npm versions from web/package-lock.json (needs Node 22)
	cd web && npm ci --no-audit --no-fund

web-test: ## Typecheck the portal and run its Jest and React Testing Library tests
	cd web && npm run typecheck && npm test -- --ci

web-build: ## Build the portal into web/dist (the Docker image does this too)
	cd web && npm run build

web-dev: ## Run the portal with hot reload at http://localhost:5173 (needs make up for the API)
	cd web && npm run dev

check-web: ## Assert the portal container serves the app and proxies /api, /graphql, and /assistant
	@set -a; . ./.env; set +a; $(PYTHON) scripts/check_web.py

lambda-zip: ## Build the extract Lambda package build/extract.zip (psycopg for Lambda's Linux)
	bash scripts/build_lambda.sh

TF = terraform -chdir=infra/terraform
TF_BOOT = terraform -chdir=infra/terraform/bootstrap

tf-check: ## terraform fmt, validate, and tests with mocked AWS (no account, nothing created)
	terraform fmt -check -recursive infra/terraform
	$(TF) init -backend=false -input=false -no-color > /dev/null
	$(TF) validate -no-color
	$(TF) test -no-color -filter=tests/modules.tftest.hcl
	$(TF) test -no-color -filter=tests/environments.tftest.hcl -var-file=envs/dev.tfvars
	$(TF) test -no-color -filter=tests/environments.tftest.hcl -var-file=envs/prod.tfvars
	$(TF_BOOT) init -backend=false -input=false -no-color > /dev/null
	$(TF_BOOT) validate -no-color
	$(TF_BOOT) test -no-color

tf-scan: ## checkov security scan of the Terraform (pip install -r infra/terraform/requirements-scan.txt)
	cd infra/terraform && checkov --config-file .checkov.yaml

tf-plan: lambda-zip ## Plan against real AWS: make tf-plan ENV=dev TF_STATE_BUCKET=... (needs AWS credentials, never applies)
	@test -n "$(ENV)" || (echo "Set ENV=dev or ENV=prod" && exit 1)
	@test -n "$(TF_STATE_BUCKET)" || (echo "Set TF_STATE_BUCKET (output of the bootstrap)" && exit 1)
	$(TF) init -input=false -reconfigure -backend-config=envs/$(ENV).backend.hcl -backend-config="bucket=$(TF_STATE_BUCKET)"
	$(TF) plan -input=false -var-file=envs/$(ENV).tfvars -out=$(ENV).tfplan

compose-check: env ## Validate docker-compose.yml with every profile
	$(COMPOSE) --profile full config --quiet && echo "docker-compose.yml is valid"
