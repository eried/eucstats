"""The unlisted /test/ page: it answers, stays out of search engines, and nothing links to it."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(db):
    from main import app
    return TestClient(app)


@pytest.mark.parametrize("path", ["/test", "/test/"])
def test_the_page_answers_and_is_not_indexed(client, path):
    r = client.get(path, follow_redirects=False)
    assert r.status_code == 200
    assert "noindex" in r.headers["x-robots-tag"] and 'content="noindex' in r.text
    assert "/api/v1/game/" in r.text and "signout" in r.text


def test_the_front_page_does_not_link_to_it(client):
    assert 'href="/test' not in client.get("/").text
