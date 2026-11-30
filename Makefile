.DEFAULT_GOAL := help
COMPOSE ?= docker compose
PYTHON ?= python3
SUBJECT ?= python
ARGS ?=

.PHONY: help init frontend build up down restart logs ps prepare status test doctor smoke shell

help: ## Show available commands
	@awk 'BEGIN {FS = ":.*## "} /^[a-z-]+:.*## / {printf "  make %-12s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

init: ## Create .env from the example only when missing
	@if test ! -f .env; then cp .env.example .env; echo "Created .env; configure a provider key before model requests."; fi

frontend: ## Export the existing pinned frontend unchanged for the image
	$(PYTHON) docker/export_frontend.py

build: frontend ## Build the frontend/backend image
	$(COMPOSE) build app

up: init build ## Start app and memory worker; wait for app health
	$(COMPOSE) up -d --wait

down: ## Stop services; preserve all stored data and model caches
	$(COMPOSE) down

restart: ## Restart services without rebuilding or deleting data
	$(COMPOSE) restart

logs: ## Follow app and worker logs
	$(COMPOSE) logs -f --tail=100

ps: ## Show container status and ports
	$(COMPOSE) ps

prepare: init ## Explicitly prepare a subject (SUBJECT=python ARGS='...')
	$(COMPOSE) run --rm --no-deps app python -m orchestration.prepare "$(SUBJECT)" $(ARGS)

status: init ## Read persisted subject preparation status
	$(COMPOSE) run --rm --no-deps app python -m orchestration.prepare "$(SUBJECT)" --status

test: init ## Run the existing offline regression suite inside the app image
	$(COMPOSE) run --rm --no-deps app python -m evaluation.qa.run_regression

doctor: init ## Verify permissions, unchanged frontend, storage and native imports
	$(COMPOSE) run --rm --no-deps app python docker/verify_runtime.py

smoke: init ## Billable small-corpus preparation smoke test (explicit opt-in)
	$(COMPOSE) run --rm --no-deps app python docker/smoke_prepare.py --allow-api

shell: init ## Open a shell inside a one-off app container
	$(COMPOSE) run --rm --no-deps app sh
