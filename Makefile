.PHONY: up down logs test lint migrate revision shell

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f api

test:
	docker compose run --rm api pytest -q

lint:
	docker compose run --rm api ruff check .

migrate:
	docker compose run --rm api alembic upgrade head

revision:
	docker compose run --rm api alembic revision --autogenerate -m "$(m)"

shell:
	docker compose run --rm api bash
