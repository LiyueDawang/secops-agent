"""uvicorn 入口：python -m uvicorn secops.api.main:app --port 8788"""

from .app import create_app

app = create_app()
