"""Minimal FastAPI entry point for ShiftMemory Stage 1."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

app = FastAPI(title="ShiftMemory", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """Return a small deployment health check."""
    return {"status": "ok"}


@app.get("/")
def home() -> FileResponse:
    """Serve the Stage 1 hello page."""
    return FileResponse(STATIC_DIR / "index.html")
