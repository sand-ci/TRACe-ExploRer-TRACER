from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles


FRONTEND_DIST_ENV = "TRACER_FRONTEND_DIST"


def mount_frontend(
    app: FastAPI,
    dist_dir: Union[str, Path],
) -> Path:
    path = Path(dist_dir).expanduser().resolve()

    if not path.is_dir():
        raise RuntimeError(
            f"{FRONTEND_DIST_ENV} does not point to a frontend build directory: {path}"
        )

    index = path / "index.html"
    if not index.is_file():
        raise RuntimeError(
            f"{FRONTEND_DIST_ENV} frontend build is missing index.html: {index}"
        )

    app.mount(
        "/",
        StaticFiles(directory=str(path), html=True),
        name="tracer-frontend-v2",
    )
    return path


def mount_frontend_from_env(app: FastAPI) -> Optional[Path]:
    value = os.getenv(FRONTEND_DIST_ENV)
    if not value:
        return None
    return mount_frontend(app, value)
