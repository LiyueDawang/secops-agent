#!/bin/sh
set -eu
echo "[entrypoint] alembic upgrade head"
python -m alembic upgrade head
echo "[entrypoint] starting api on ${SECOPS_HOST:-0.0.0.0}:${SECOPS_PORT:-8788}"
exec python -m secops.platform.api

