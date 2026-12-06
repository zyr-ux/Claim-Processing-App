from fastapi import Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def create_session_factory(database_url: str):
    app_engine = create_engine(database_url, pool_pre_ping=True)
    return app_engine, sessionmaker(
        bind=app_engine, autoflush=False, expire_on_commit=False
    )


def get_db(request: Request):
    with request.app.state.session_factory() as session:
        yield session
