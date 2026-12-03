from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from agentprobe.main import create_app
from agentprobe.store import Store


@pytest.fixture()
def db():
    root = Path(".agentprobe/test-databases")
    root.mkdir(parents=True, exist_ok=True)
    db = Store(f"sqlite:///{(root / (uuid4().hex + '.db')).resolve().as_posix()}")
    db.initialize()
    db.seed()
    try:
        yield db
    finally:
        db.engine.dispose()


@pytest.fixture()
def client(db):
    with TestClient(create_app(db), client=("127.0.0.1", 45000)) as client:
        client.get("/api/session").raise_for_status()
        yield client
