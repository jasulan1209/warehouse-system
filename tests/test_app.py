import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "t.db")})
    return app.test_client()


def login(c, user="admin", pw="admin123"):
    return c.post("/login", data={"username": user, "password": pw}, follow_redirects=True)


def test_login_required(client):
    assert client.get("/products").status_code == 302


def test_wrong_password(client):
    assert "Неверный логин".encode() in login(client, pw="bad").data


def test_incoming_increases_stock(client):
    login(client)
    client.post("/movements/new", data={"product_id": 1, "type": "in", "quantity": 5})
    assert "17".encode() in client.get("/products").data


def test_cannot_write_off_more_than_stock(client):
    login(client)
    r = client.post("/movements/new", data={"product_id": 1, "type": "out", "quantity": 999},
                    follow_redirects=True)
    assert "Недостаточно товара".encode() in r.data


def test_storekeeper_cannot_delete(client):
    login(client, "store", "store123")
    r = client.post("/products/1/delete", follow_redirects=True)
    assert "Недостаточно прав".encode() in r.data


def test_reports_and_csv(client):
    login(client)
    assert "Стоимость запасов".encode() in client.get("/reports").data
    assert b"A-001" in client.get("/reports/export.csv").data
