SHELL := /bin/bash
export PATH := $(CURDIR)/.venv/bin:$(PATH)

.PHONY: run test lint
run:
	cd backend && alembic upgrade head
	@set -e; cd backend; uvicorn app.main:create_app --factory --reload & api=$$!; \
	trap 'kill "$$api" 2>/dev/null || true' EXIT; \
	cd ../frontend; npm run dev

test:
	cd backend && pytest
	cd frontend && npm run type-check

lint:
	cd backend && ruff check . && ruff format --check .
	cd frontend && npm run lint

.PHONY: seed-demo
seed-demo:
	cd backend && alembic upgrade head
	cd backend && python -m app.seed
