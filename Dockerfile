FROM python:3.12-slim

ENV PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt .
RUN pip install --disable-pip-version-check \
    -i https://pypi.tuna.tsinghua.edu.cn/simple \
    -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY src ./src
COPY scripts/docker-entrypoint.sh ./docker-entrypoint.sh
RUN chmod +x ./docker-entrypoint.sh

EXPOSE 8788
CMD ["/app/docker-entrypoint.sh"]
