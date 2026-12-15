# Veridex — common development tasks. Run `make help` for the list.

PYTHON ?= python3
VENV   ?= .venv
BIN    := $(VENV)/bin
NPM    ?= npm

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  \033[1m%-12s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)

.PHONY: install
install: $(BIN)/python ## Install backend and frontend dependencies
	$(BIN)/pip install -q -r requirements-dev.txt
	cd web && $(NPM) ci

.PHONY: dev
dev: ## Run the API (:8000) and the web app (:5173) with hot reload
	./scripts/dev.sh

.PHONY: api
api: ## Run only the API with auto-reload
	$(BIN)/uvicorn app.api.main:app --reload --port 8000

.PHONY: web
web: ## Run only the web app dev server
	cd web && $(NPM) run dev

.PHONY: build
build: ## Build the production web bundle (served by the API from web/dist)
	cd web && $(NPM) run build

.PHONY: serve
serve: build ## Build the web app and serve everything from one process on :8000
	$(BIN)/uvicorn app.api.main:app --port 8000

.PHONY: test
test: ## Run the backend test suite
	$(BIN)/pytest -q

.PHONY: eval
eval: ## Run the analytical evaluation benchmark
	PYTHONPATH=. $(BIN)/python eval/run_eval.py

.PHONY: lint
lint: ## Lint and type-check everything
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	cd web && $(NPM) run lint && $(NPM) run typecheck

.PHONY: format
format: ## Auto-format backend and frontend code
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .
	cd web && $(NPM) run format

.PHONY: check
check: lint test eval build ## Everything CI runs

.PHONY: docker
docker: ## Build and run the production container on :8000
	docker compose up --build
