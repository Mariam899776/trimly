"""Entry point for hosts that run `uvicorn main:app` or `python main.py` (Railway, Render, Heroku-style)."""
import os

from app.main import app  # noqa: F401  (exposed for `uvicorn main:app`)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")),
                workers=int(os.environ.get("WEB_CONCURRENCY", "2")), proxy_headers=True, forwarded_allow_ips="*")
