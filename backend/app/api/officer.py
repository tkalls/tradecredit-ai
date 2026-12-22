"""Who is acting. A stand-in for a login: a real one replaces this function and nothing else."""

import re
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.services.pipeline import ACTOR as WORKER

# The name goes into the audit log, so it's short, on one line, and can't pass for the worker.
_NAME = re.compile(r"\w[\w .'@-]{0,79}")


def current_officer(x_officer: Annotated[str | None, Header()] = None) -> str:
    name = (x_officer or "").strip()
    if not _NAME.fullmatch(name) or name.casefold() == WORKER:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "X-Officer must name who is acting: up to 80 letters, digits, spaces or . ' @ _ -",
        )
    return name


Officer = Annotated[str, Depends(current_officer)]
