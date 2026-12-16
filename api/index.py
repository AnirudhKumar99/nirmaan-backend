"""Vercel Python serverless entrypoint re-exporting the FastAPI app."""

from .main import app

__all__ = ["app"]
