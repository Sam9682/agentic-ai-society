"""Web foundation: token, Origin, path confinement, session, static fallback."""

from pathlib import Path

import pytest
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from cli_agentic_society import __version__
from cli_agentic_society.web.app import create_app
from cli_agentic_society.web.security import (
    PathConfinementError,
    confine_path,
    generate_token,
    origin_is_same,
    require_same_origin,
    require_token,
    token_matches,
)

TOKEN = "t0ken"
H = {"X-CAS-Token": TOKEN}


def _client(tmp_path: Path, **kw: object) -> TestClient:
    app = create_app(workspace=tmp_path, token=TOKEN, runtime_override="mock", **kw)  # type: ignore[arg-type]
    return TestClient(app)


def test_health_is_open(tmp_path: Path) -> None:
    assert _client(tmp_path).get("/health").json() == {"status": "ok"}


def test_api_requires_token(tmp_path: Path) -> None:
    c = _client(tmp_path)
    assert c.get("/api/session").status_code == 401
    assert c.get("/api/session", headers={"X-CAS-Token": "bad"}).status_code == 401


def test_session_content(tmp_path: Path) -> None:
    body = _client(tmp_path).get("/api/session", headers=H).json()
    assert body["version"] == __version__
    assert body["runtime"]["mode"] == "mock"
    assert body["workspace"] == str(tmp_path.resolve())
    assert body["token_set"] is True
    assert TOKEN not in str(body)


def test_session_without_runtime_reports_reason(tmp_path: Path) -> None:
    c = TestClient(create_app(workspace=tmp_path, token=TOKEN))
    rt = c.get("/api/session", headers=H).json()["runtime"]
    assert rt["mode"] is None and rt["reason"]


def test_unknown_api_route_is_404_json(tmp_path: Path) -> None:
    assert _client(tmp_path).get("/api/nope", headers=H).status_code == 404
    assert _client(tmp_path).get("/api/nope").status_code == 404


def test_origin_rules(tmp_path: Path) -> None:
    assert origin_is_same("http://testserver", "testserver")
    assert not origin_is_same("http://evil.example", "testserver")
    assert not origin_is_same(None, "testserver")
    assert not origin_is_same("null", "testserver")


def test_non_get_requires_same_origin(tmp_path: Path) -> None:
    # No POST routes exist yet: attach a probe router guarded by the same dependencies.
    app = create_app(workspace=tmp_path, token=TOKEN, runtime_override="mock")
    probe = APIRouter(
        prefix="/api", dependencies=[Depends(require_token), Depends(require_same_origin)]
    )

    @probe.post("/probe")
    async def _probe() -> dict[str, bool]:
        return {"ok": True}

    app.include_router(probe)
    c = TestClient(app)
    assert c.post("/api/probe", headers=H).status_code == 403
    bad = {**H, "Origin": "http://evil.example"}
    assert c.post("/api/probe", headers=bad).status_code == 403
    ok = {**H, "Origin": "http://testserver"}
    assert c.post("/api/probe", headers=ok).status_code == 200
    assert c.post("/api/probe", headers={"Origin": "http://testserver"}).status_code == 401


def test_no_cors_headers(tmp_path: Path) -> None:
    r = _client(tmp_path).get("/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_static_fallback_and_not_built(tmp_path: Path) -> None:
    static = tmp_path / "static"
    static.mkdir()
    c = _client(tmp_path, static_dir=static)
    r = c.get("/")
    assert r.status_code == 503 and "UI not built" in r.text
    (static / "index.html").write_text("<html>spa</html>")
    (static / "a.txt").write_text("asset")
    assert c.get("/some/route").text == "<html>spa</html>"
    assert c.get("/a.txt").text == "asset"
    assert c.get("/..%2f..%2fetc/passwd").text == "<html>spa</html>"


def test_packaged_placeholder_is_served(tmp_path: Path) -> None:
    r = _client(tmp_path).get("/")
    assert r.status_code == 200 and 'id="root"' in r.text


def test_confine_path(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    assert confine_path(tmp_path, "a/b.yaml") == tmp_path.resolve() / "a" / "b.yaml"
    assert confine_path(tmp_path, str(tmp_path / "a")) == tmp_path.resolve() / "a"
    for bad in ["", "../x", "a/../../x", "/etc/passwd", "a\\..\\x", "a\x00b"]:
        with pytest.raises(PathConfinementError):
            confine_path(tmp_path, bad)


def test_confine_path_rejects_symlink_escape(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "link").symlink_to(tmp_path)
    with pytest.raises(PathConfinementError):
        confine_path(ws, "link/x")


@settings(max_examples=100)
@given(st.text(min_size=1, max_size=40))
def test_property_confined_result_stays_inside(raw: str) -> None:
    """**Validates: Requirements path confinement**"""
    ws = Path("/tmp").resolve()
    try:
        out = confine_path(ws, raw)
    except PathConfinementError:
        return
    assert out.is_relative_to(ws)


@settings(max_examples=100)
@given(st.text(max_size=40), st.text(max_size=40))
def test_property_token_match_iff_equal(a: str, b: str) -> None:
    """**Validates: Requirements token check**"""
    assert token_matches(a, b) == (a != "" and a == b)


def test_generate_token_unique() -> None:
    assert generate_token() != generate_token()
    assert len(generate_token()) >= 32
