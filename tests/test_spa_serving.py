"""Serving the built web app from the API without shadowing API routes."""

from __future__ import annotations

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api.spa import mount_spa


@pytest.fixture()
def client(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>Veridex</title>")
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)")
    (tmp_path / "favicon.svg").write_text("<svg/>")

    app = FastAPI()

    @app.get("/api/v1/things/{thing_id}")
    def get_thing(thing_id: str):
        raise HTTPException(status_code=404, detail="Thing not found.")

    assert mount_spa(app, tmp_path)
    return TestClient(app)


def test_client_routes_fall_back_to_index(client):
    for path in ("/", "/projects/abc/datasets/def"):
        res = client.get(path)
        assert res.status_code == 200
        assert "<title>Veridex</title>" in res.text
        assert res.headers["cache-control"] == "no-cache"


def test_assets_are_immutable_and_root_files_served(client):
    res = client.get("/assets/app-abc123.js")
    assert res.status_code == 200
    assert "immutable" in res.headers["cache-control"]
    assert client.get("/favicon.svg").text == "<svg/>"
    assert client.get("/assets/missing.js").status_code == 404


def test_api_404s_are_not_masked(client):
    res = client.get("/api/v1/things/1")
    assert res.status_code == 404
    assert res.json() == {"detail": "Thing not found."}
    assert client.get("/api/v1/unknown").status_code == 404
    assert client.post("/projects/abc").status_code in (404, 405)


def test_no_build_means_api_only(tmp_path):
    assert mount_spa(FastAPI(), tmp_path / "missing") is False
