# conftest.py
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from main import app
from bridge.database import Base, get_db
from bridge.router import get_executor
from bridge import models  # noqa: F401

@pytest.fixture
def scheduled():
    return []

@pytest.fixture
def client(scheduled):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    def fake_get_executor():
        def fake_executor(payload):
            scheduled.append(payload)

        return fake_executor

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_executor] = fake_get_executor
    yield TestClient(app)
    app.dependency_overrides.clear()

@pytest.fixture
def db():
    engine = create_engine("sqlite://")      # in-memory, thrown away after each test
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session