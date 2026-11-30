class PermanentError(Exception):
    """A failure no retry can fix (bad key, bad request), so the worker stops at once."""
