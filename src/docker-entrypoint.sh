#!/bin/sh
# Aplica as migrações (idempotente) antes de iniciar a aplicação.
set -e

python manage.py migrate --noinput

exec "$@"
