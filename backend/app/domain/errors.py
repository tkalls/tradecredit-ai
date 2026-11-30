"""Errors that mean something to the pipeline, whichever adapter raised them."""


class PermanentError(Exception):
    """An error that retrying can't fix, so the application goes straight to FAILED."""
