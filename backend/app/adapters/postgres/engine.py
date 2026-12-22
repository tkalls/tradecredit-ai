"""Opens the database that TC_DATABASE_URL names."""

from sqlalchemy import Engine, create_engine, make_url


def open_engine(url: str) -> Engine:
    """A pool of connections. Nothing connects until the first query."""
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        # Without this a failed query puts its values, a borrower's text, in logs and audit reasons.
        hide_parameters=True,
        pool_pre_ping=True,  # a connection the server dropped is replaced, not handed out
        connect_args={"options": "-c timezone=UTC"},  # or times come back in the server's zone
    )
