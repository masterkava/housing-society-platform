# `make help` lists the commands.
COMPOSE := docker compose -f infrastructure/docker/compose.yaml
RUN := cd backend && uv run --frozen

.PHONY: help setup db stack stop contracts check test smoke restore-drill

help: ## Show this list
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed -E 's/:.*## /\t/' | expand -t 16

setup: ## Install everything for local work
	cd backend && uv sync --frozen
	pnpm install --frozen-lockfile

db: ## Start PostgreSQL and Redis
	$(COMPOSE) up -d --wait postgres redis

stack: ## Build the image and start every process, with synthetic users
	$(COMPOSE) --profile stack up -d --build --wait

stop: ## Stop everything and delete the local data
	$(COMPOSE) --profile stack down --volumes

contracts: ## Rewrite the committed API and event contracts, and the TypeScript client
	$(RUN) python -m scripts.contracts write
	pnpm generate

check: ## Format, lint, types, module boundaries and contracts
	$(RUN) ruff format --check .
	$(RUN) ruff check .
	$(RUN) mypy
	$(RUN) lint-imports
	$(RUN) python -m scripts.contracts check
	pnpm typecheck

test: db ## Run all tests on real PostgreSQL
	$(RUN) pytest -n auto
	pnpm test

smoke: ## Drive the running stack from outside
	$(RUN) python -m scripts.smoke

restore-drill: ## Back up the running stack and restore it onto a new server
	$(RUN) python -m scripts.restore_drill
