.PHONY: install up down migrate test lint fmt typecheck demo reconcile admin purge

install:
	uv sync

up:
	test -f .env || cp .env.example .env
	docker compose up --build -d

down:
	docker compose down

migrate:
	uv run alembic upgrade head

# Needs Postgres from `docker compose up -d postgres` (creates wallet and wallet_test).
test:
	uv run pytest -q

lint:
	uv run ruff check .

fmt:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src

# Fires concurrent transfers at the running API and prints the reconciliation result.
demo:
	docker compose exec api python scripts/demo.py

reconcile:
	docker compose exec api python -m wallet.cli reconcile

# make admin EMAIL=ops@wallets.dev PASSWORD=...
admin:
	docker compose exec api python -m wallet.cli create-admin $(EMAIL) $(PASSWORD)

purge:
	docker compose exec api python -m wallet.cli purge-idempotency
