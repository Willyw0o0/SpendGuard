# SpendGuard developer commands. Run `make help` to list them.
# Recipes must be indented with a tab, not spaces.

COMPOSE := docker compose
PYTHON  ?= python3

.DEFAULT_GOAL := help
.PHONY: help env setup up up-full down reset ps logs lint fmt test test-unit demo compose-check

help: ## List available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "} {printf "  %-14s %s\n", $$1, $$2}'

env: ## Create .env from .env.example if it does not exist
	@test -f .env || (cp .env.example .env && echo "Created .env from .env.example")

setup: env ## Install dev tools and git hooks
	$(PYTHON) -m pip install -r requirements-dev.txt
	pre-commit install

up: env ## Build and start the core stack, wait until it is healthy
	$(COMPOSE) up -d --build --wait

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

demo: up ## Seed reference data, stream 500 transactions, show what landed
	$(COMPOSE) --profile demo build generator
	$(COMPOSE) run --rm generator seed
	$(COMPOSE) run --rm generator stream --count 500 --rate 0
	@echo "Waiting for the consumer to catch up..."
	@sleep 5
	@set -a; . ./.env; set +a; \
	$(COMPOSE) exec -T postgres psql -U $$POSTGRES_USER -d $$APP_DB -f - < scripts/demo_summary.sql

compose-check: env ## Validate docker-compose.yml with every profile
	$(COMPOSE) --profile full config --quiet && echo "docker-compose.yml is valid"
