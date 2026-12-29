.PHONY: db-up db-down run test check

.env:
	cp .env.example .env

db-up: .env
	docker compose --env-file .env up -d --wait postgres

db-down:
	docker compose down

run: db-up
	uv run python -m saneamento

test: db-up
	uv run pytest

check:
	uv run ruff check src tests && uv run mypy src tests
