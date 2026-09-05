#!/bin/sh
# Interrompe no primeiro erro; nenhuma saída de verificação é mascarada por pipe.
set -e
docker compose exec -T api python -m ruff format --check .
docker compose exec -T api python -m ruff check .
docker compose exec -T api python manage.py makemigrations --check --dry-run
docker compose exec -T api python manage.py check
docker compose exec -T api python -m pytest -q
