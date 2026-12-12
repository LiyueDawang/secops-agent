r"""python -m secops.platform.api 的入口：不依赖 PowerShell 执行策略。

    .\.venv\Scripts\python.exe -m secops.platform.api
    $env:SECOPS_DATABASE_URL = "postgresql+psycopg2://..."
    .\.venv\Scripts\python.exe -m secops.platform.api
"""

from __future__ import annotations

import os

import uvicorn

from secops.platform.api.app import create_app


def main() -> None:
    host = os.environ.get("SECOPS_HOST", "127.0.0.1")
    port = int(os.environ.get("SECOPS_PORT", "8788"))
    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level=os.environ.get("SECOPS_LOG_LEVEL", "info"),
    )


if __name__ == "__main__":
    main()

