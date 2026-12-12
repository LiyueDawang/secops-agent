"""uvicorn 入口：python -m uvicorn secops.platform.api.main:app --port 8788"""

from secops.platform.api.app import create_app

app = create_app()

