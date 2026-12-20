from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.spa import SpaStaticMiddleware, frontend_dist_dir


def make_client(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>spa</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    api = FastAPI()

    @api.get("/teams")
    def teams():
        return {"teams": []}

    @api.get("/integrations/google/callback")
    def callback():
        return {"callback": True}

    api.add_middleware(SpaStaticMiddleware, dist_dir=frontend_dist_dir(str(tmp_path)))
    return TestClient(api)


def test_page_navigation_gets_index_but_fetch_reaches_api(tmp_path):
    client = make_client(tmp_path)
    assert client.get("/teams", headers={"Accept": "text/html"}).text == "<html>spa</html>"
    assert client.get("/projects/abc/graph", headers={"Accept": "text/html"}).text == "<html>spa</html>"
    assert client.get("/teams").json() == {"teams": []}


def test_static_assets_and_api_callbacks(tmp_path):
    client = make_client(tmp_path)
    response = client.get("/assets/app.js")
    assert response.text == "console.log(1)"
    assert "immutable" in response.headers["cache-control"]
    assert client.get("/integrations/google/callback", headers={"Accept": "text/html"}).json() == {"callback": True}
    assert client.post("/teams").status_code == 405


def test_missing_dist_disables_middleware(tmp_path):
    assert frontend_dist_dir(None) is None
    assert frontend_dist_dir(str(tmp_path / "missing")) is None
