SHELL := /bin/bash
VENV := backend/.venv/bin
# plain `make` runs the fast test suite
.DEFAULT_GOAL := test
-include mk/ariful.mk mk/yeaser.mk mk/ragib.mk

.PHONY: setup db-up db-reset api worker fe up down restart-backend test test-int test-accept test-all lint arch fmt evidence

setup:            ## create the Python venv and install backend + frontend dependencies (pinned)
	cd backend && python3.12 -m venv .venv && .venv/bin/pip install -U pip && .venv/bin/pip install -r requirements.lock && .venv/bin/pip install -e ".[dev]" --no-deps
	cd frontend && npm ci
db-up:            ## start only PostgreSQL
	docker compose up -d postgres
db-reset:         ## drop + recreate schema + seed (development only)
	cd backend && .venv/bin/python -m chabagan.entrypoints.cli db-reset
api:              ## one API instance with hot reload on :8080
	cd backend && .venv/bin/uvicorn chabagan.entrypoints.api.app:create_app --factory --reload --port 8080
worker:           ## all worker loops
	cd backend && .venv/bin/python -m chabagan.entrypoints.worker
fe:               ## Next.js dev server on :3000
	cd frontend && npm run dev
up:               ## full stack in Docker (grows in A7)
	docker compose up -d --build
down:
	docker compose down
restart-backend:  ## used for "swap an adapter by config" during judging
	docker compose restart api1 api2 worker
test:             ## FAST suite - run after EVERY step (unit + contract + architecture)
	cd backend && .venv/bin/pytest -q -m "not integration and not acceptance and not llm and not chaos"
	cd backend && .venv/bin/lint-imports --config importlinter.ini
test-int:         ## needs `make db-up`
	cd backend && .venv/bin/pytest -q -m integration || [ $$? -eq 5 ]   # 5 = no tests collected yet
test-accept:      ## scenario runs A-R in-process
	cd backend && .venv/bin/pytest -q -m acceptance || [ $$? -eq 5 ]   # 5 = no tests collected yet
test-all: test test-int test-accept
	cd frontend && npm test -- --run
lint:
	cd backend && .venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
	cd frontend && npm run lint
fmt:
	cd backend && .venv/bin/ruff format src tests && .venv/bin/ruff check --fix src tests
arch:
	cd backend && .venv/bin/lint-imports --config importlinter.ini