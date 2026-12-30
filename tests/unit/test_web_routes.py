"""TestClient tests for every read-only web route (web-ui task 2.2).

Covers populated and empty stores, unknown ids (404 text equals the CLI text), path confinement,
redaction, token and Origin rules, the fictitious flag and CLI byte-compat of the values.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from cli_agentic_society.cli import app as cli_app
from cli_agentic_society.data import data_path
from cli_agentic_society.enums import ExitCode
from cli_agentic_society.web.app import create_app

SRC = Path(__file__).resolve().parents[2]
TOKEN = "t0ken-for-route-tests"
H = {"X-CAS-Token": TOKEN}
SAME = {**H, "Origin": "http://testserver"}
HIDDEN = "hidden-zq9-marker"  # created inside the workspace by the store
runner = CliRunner()
CONFIG = f"""schema_version: 1
runtime: mock
policy: policies/strict.yaml
default_model: mock-small
models:
  mock-small: {{backend: mock, name: mock-small}}
  baseline-model: {{backend: mock, name: baseline-model}}
  default: {{backend: mock, name: default}}
store:
  runs_dir: runs
  db_path: runs/cas.sqlite
  architectures_dir: architectures
  skills_dir: skills
  hidden_tests_dir: {HIDDEN}
"""


def _workspace(root: Path) -> Path:
    root.mkdir()
    for name in ("experiments", "benchmarks", "config", "docs"):
        shutil.copytree(SRC / name, root / name, ignore=shutil.ignore_patterns("local.yaml"))
    for name in ("architectures", "skills"):
        shutil.copytree(data_path(name), root / name)
    (root / "config/e2e.yaml").write_text(CONFIG, encoding="utf-8")
    return root


def _rel(text: str, root: Path) -> str:
    """The web layer resolves store paths against the workspace; the CLI prints them relative
    to the cwd (the workspace here). Strip the prefix before comparing."""
    return text.replace(f"{root.resolve()}/", "").replace(f"{root}/", "")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _client(root: Path) -> TestClient:
    app = create_app(config_path=root / "config/e2e.yaml", workspace=root, token=TOKEN)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _restore_cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests that run the CLI chdir into the workspace; monkeypatch restores the cwd."""
    monkeypatch.chdir(Path.cwd())


@pytest.fixture(scope="module")
def smoke(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Path, str]]:
    root = _workspace(tmp_path_factory.mktemp("routes") / "ws")
    mp = pytest.MonkeyPatch()
    mp.chdir(root)
    try:
        res = runner.invoke(
            cli_app,
            ["experiment", "run", "experiments/smoke.yaml", "--config", "config/e2e.yaml"],
        )
        assert res.exit_code == ExitCode.OK, res.output
        found = re.search(r"experiment: (exp_[0-9a-f]+) \(completed\)", res.output)
        assert found, res.output
        yield root, found.group(1)
    finally:
        mp.undo()


def _get_routes(eid: str) -> list[str]:
    return [
        "/api/session",
        "/api/doctor",
        "/api/config",
        "/api/manifests",
        "/api/skills",
        "/api/skills/critic",
        "/api/architectures",
        "/api/experiments",
        f"/api/experiments/{eid}",
        f"/api/experiments/{eid}/status",
        f"/api/experiments/{eid}/report",
        f"/api/experiments/{eid}/export",
        f"/api/search/{eid}/status",
    ]


# ---- populated ---------------------------------------------------------------------------


def test_every_read_route_answers_on_populated_store(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    c.post(f"/api/experiments/{eid}/report", headers=SAME)
    for url in _get_routes(eid):
        r = c.get(url, headers=H)
        assert r.status_code == 200, (url, r.text)
    arch = c.get("/api/architectures", headers=H).json()["architectures"][0]["file"]
    assert c.get(f"/api/architectures/{arch}", headers=H).status_code == 200
    assert c.post("/api/architectures/validate", headers=SAME, json={"files": [arch]}).json()[
        "all_valid"
    ] is True


def test_fictitious_flag_on_mock_data(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    assert c.get("/api/session", headers=H).json()["runtime"]["fictitious"] is True
    assert c.get("/api/doctor", headers=H).json()["fictitious"] is True
    assert c.get("/api/config", headers=H).json()["fictitious"] is True
    assert c.get("/api/experiments", headers=H).json()["experiments"][0]["fictitious"] is True
    detail = c.get(f"/api/experiments/{eid}", headers=H).json()
    assert detail["fictitious"] is True and "fictitious" in detail["note"]
    assert c.get(f"/api/experiments/{eid}/status", headers=H).json()["fictitious"] is True
    assert c.get(f"/api/experiments/{eid}/export", headers=H).json()["fictitious"] is True
    built = c.post(f"/api/experiments/{eid}/report", headers=SAME).json()
    assert built["fictitious"] is True and built["banner"]
    assert c.get(f"/api/experiments/{eid}/report", headers=H).json()["fictitious"] is True


def test_experiment_events_tail(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    lines = (root / "runs" / eid / "events.jsonl").read_text(encoding="utf-8").splitlines()
    r = c.get(f"/api/experiments/{eid}/events", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["next"] == len(lines) == len(body["events"])
    assert body["events"][0] == json.loads(lines[0])
    page = c.get(f"/api/experiments/{eid}/events?after=2&limit=3", headers=H).json()
    assert page["events"] == [json.loads(x) for x in lines[2:5]] and page["next"] == 5
    end = c.get(f"/api/experiments/{eid}/events?after={len(lines)}", headers=H).json()
    assert end["events"] == [] and end["next"] == len(lines)
    assert c.get("/api/experiments/exp_nope/events", headers=H).json()["events"] == []
    assert c.get("/api/experiments/..%2F..%2Fetc/events", headers=H).status_code in (404, 422)


# ---- empty store -------------------------------------------------------------------------


def test_empty_store_every_route(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "empty")
    c = _client(root)
    assert c.get("/api/experiments", headers=H).json()["experiments"] == []
    r = c.get("/api/experiments/exp_nope", headers=H)
    assert r.status_code == 404
    assert r.json()["detail"].startswith("unknown experiment: exp_nope")
    for url in ("/api/experiments/exp_nope/status", "/api/experiments/exp_nope/report",
                "/api/experiments/exp_nope/export", "/api/search/exp_nope/status"):
        r = c.get(url, headers=H)
        assert r.status_code == 404, url
        assert r.json()["detail"].startswith("no database at "), url
    os.chdir(root)
    cli = runner.invoke(cli_app, ["experiment", "status", "exp_nope", "--config",
                                  "config/e2e.yaml"])
    assert cli.exit_code != 0
    api = c.get("/api/experiments/exp_nope/status", headers=H).json()["detail"]
    assert _flat(_rel(api, root)) in _flat(cli.output)
    for url in ("/api/doctor", "/api/config", "/api/manifests", "/api/skills",
                "/api/architectures"):
        assert c.get(url, headers=H).status_code == 200, url
    assert not (root / "runs").exists()


def test_empty_architectures_dir_message(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "noarch")
    shutil.rmtree(root / "architectures")
    (root / "architectures").mkdir()
    body = _client(root).get("/api/architectures", headers=H).json()
    assert body["architectures"] == [] and body["message"].startswith("no architecture files")


# ---- unknown ids and names: text equals the CLI text -------------------------------------


def test_unknown_texts_equal_cli(smoke: tuple[Path, str]) -> None:
    root, _ = smoke
    c = _client(root)
    os.chdir(root)
    cases = [
        (["experiment", "show", "exp_nope", "--config", "config/e2e.yaml"],
         "/api/experiments/exp_nope"),
        (["experiment", "status", "exp_nope", "--config", "config/e2e.yaml"],
         "/api/experiments/exp_nope/status"),
        (["skills", "show", "nope", "--skills-dir", "skills"], "/api/skills/nope"),
    ]
    for args, url in cases:
        cli = runner.invoke(cli_app, args)
        assert cli.exit_code == int(ExitCode.INVALID_CONFIG)
        r = c.get(url, headers=H)
        assert r.status_code == 404
        detail = _rel(r.json()["detail"], root)
        assert f"error: {_flat(detail)}" == _flat(cli.output), (detail, cli.output)


# ---- path confinement --------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "..%2Fconfig%2Fe2e.yaml",
        "..%5Cconfig%5Ce2e.yaml",
        "%2Fetc%2Fpasswd",
        "%2Fetc%2Fpasswd.yaml",
        "sub%2Fa.yaml",
        "..yaml",
        "..",
        "a0.txt",
        "missing.yaml",
    ],
)
def test_architecture_name_confinement(smoke: tuple[Path, str], name: str) -> None:
    root, _ = smoke
    r = _client(root).get(f"/api/architectures/{name}", headers=H)
    assert r.status_code == 404
    assert "root:" not in r.text


def test_architecture_symlink_outside_is_refused(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "ws")
    outside = tmp_path / "outside.yaml"
    outside.write_text("secret: value\n", encoding="utf-8")
    link = root / "architectures" / "evil.yaml"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not supported")
    c = _client(root)
    r = c.get("/api/architectures/evil.yaml", headers=H)
    assert r.status_code == 404 and "secret" not in r.text
    v = c.post("/api/architectures/validate", headers=SAME, json={"files": ["evil.yaml"]})
    assert v.status_code == 404 and "secret" not in v.text


def test_validate_rejects_bad_names(smoke: tuple[Path, str]) -> None:
    c = _client(smoke[0])
    for bad in ("../x.yaml", "/etc/passwd", "a/b.yaml", "x.txt"):
        r = c.post("/api/architectures/validate", headers=SAME, json={"files": [bad]})
        assert r.status_code == 404, bad


def test_manifest_symlink_outside_is_skipped(tmp_path: Path) -> None:
    root = _workspace(tmp_path / "ws")
    outside = tmp_path / "outside.yaml"
    outside.write_text("name: leaked-manifest\n", encoding="utf-8")
    try:
        (root / "experiments" / "evil.yaml").symlink_to(outside)
    except OSError:
        pytest.skip("symlinks not supported")
    r = _client(root).get("/api/manifests", headers=H)
    files = [m["file"] for m in r.json()["manifests"]]
    assert "evil.yaml" not in files and "smoke.yaml" in files
    assert "leaked-manifest" not in r.text


def test_manifest_names_are_plain_file_names(smoke: tuple[Path, str]) -> None:
    rows = _client(smoke[0]).get("/api/manifests", headers=H).json()["manifests"]
    assert rows and all("/" not in m["file"] and ".." not in m["file"] for m in rows)


# ---- redaction ---------------------------------------------------------------------------


def test_no_secrets_or_hidden_paths_in_any_response(
    smoke: tuple[Path, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, eid = smoke
    monkeypatch.setenv("CAO_API_TOKEN", "super-secret-token-value")
    monkeypatch.setenv("CAO_BASE_URL", "http://secret-host.invalid:9999")
    monkeypatch.setenv("CAS_OTHER_ENV", "other-env-value-123")
    c = _client(root)
    c.post(f"/api/experiments/{eid}/report", headers=SAME)
    for url in _get_routes(eid) + ["/api/architectures/a0_baseline.yaml"]:
        text = c.get(url, headers=H).text
        for forbidden in ("super-secret-token-value", "secret-host.invalid",
                          "other-env-value-123", HIDDEN, TOKEN):
            assert forbidden not in text, (url, forbidden)
    cfg = c.get("/api/config", headers=H).json()
    assert cfg["store"]["hidden_tests_configured"] is True
    assert cfg["environment"]["cao_api_token_set"] is True
    assert set(cfg["environment"]) == {
        "cao_api_token_set", "cao_base_url_valid", "cao_base_url_error"
    }
    assert "CAO_API_TOKEN" not in json.dumps(cfg["environment"])
    monkeypatch.delenv("CAO_API_TOKEN")
    cfg = c.get("/api/config", headers=H).json()
    assert cfg["environment"]["cao_api_token_set"] is False


def test_session_reports_token_only_as_flag(smoke: tuple[Path, str]) -> None:
    r = _client(smoke[0]).get("/api/session", headers=H)
    assert r.json()["token_set"] is True and TOKEN not in r.text


# ---- token and Origin --------------------------------------------------------------------


def test_token_required_on_every_api_get(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    for url in _get_routes(eid) + ["/api/architectures/a0_baseline.yaml"]:
        assert c.get(url).status_code == 401, url
        assert c.get(url, headers={"X-CAS-Token": "wrong"}).status_code == 401, url
    assert c.get("/health").status_code == 200


def test_post_routes_need_token_and_same_origin(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    c = _client(root)
    posts = ["/api/architectures/validate", f"/api/experiments/{eid}/report"]
    for url in posts:
        assert c.post(url).status_code == 401
        assert c.post(url, headers={"Origin": "http://testserver"}).status_code == 401
        assert c.post(url, headers=H).status_code == 403  # no Origin
        for origin in ("http://evil.example", "null", "http://testserver.evil.example",
                       "ftp://testserver", "http://testserver/path"):
            r = c.post(url, headers={**H, "Origin": origin})
            assert r.status_code == 403, (url, origin)
        assert c.post(url, headers=SAME).status_code == 200
    # GET does not need an Origin header
    assert c.get("/api/skills", headers=H).status_code == 200


def test_no_cors_headers(smoke: tuple[Path, str]) -> None:
    r = _client(smoke[0]).get("/api/skills", headers={**H, "Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in r.headers


# ---- byte-compat with the CLI plain output -----------------------------------------------


def _cells(line: str) -> list[str]:
    return [x for x in re.split(r"\s{2,}|\t", line.strip()) if x]


def test_skills_list_values_equal_cli(smoke: tuple[Path, str]) -> None:
    root, _ = smoke
    os.chdir(root)
    cli = runner.invoke(cli_app, ["skills", "list", "--skills-dir", "skills"])
    assert cli.exit_code == 0, cli.output
    rows = _client(root).get("/api/skills", headers=H).json()["skills"]
    assert rows
    lines = cli.output.splitlines()
    for row in rows:
        line = next(ln for ln in lines if ln.split()[:1] == [row["name"]])
        assert line.split() == [row["name"], row["version"], row["content_hash"]]
    skill = runner.invoke(cli_app, ["skills", "show", "critic", "--skills-dir", "skills"])
    detail = _client(root).get("/api/skills/critic", headers=H).json()
    for key in ("name", "version", "content_hash", "source_commit", "path"):
        assert f"{key}: {_rel(str(detail[key]), root)}" in skill.output, key
    assert detail["body"].strip().splitlines()[0] in skill.output


def test_architectures_values_equal_cli(smoke: tuple[Path, str]) -> None:
    root, _ = smoke
    os.chdir(root)
    cli = runner.invoke(cli_app, ["architectures", "list", "--config", "config/e2e.yaml"])
    assert cli.exit_code == 0, cli.output
    c = _client(root)
    rows = c.get("/api/architectures", headers=H).json()["architectures"]
    assert rows
    lines = cli.output.splitlines()
    for r in rows:
        line = next(ln for ln in lines if ln.startswith(r["file"]))
        assert line.split("\t") == [r["file"], r["name"], str(r["nodes"]), r["coordination"],
                                    r["status"]]
    first = rows[0]["file"]
    shown = runner.invoke(cli_app, ["architectures", "show", f"architectures/{first}"])
    assert shown.exit_code == 0, shown.output
    doc = json.loads(shown.output)
    api = c.get(f"/api/architectures/{first}", headers=H).json()
    assert api["hash"] == doc["hash"] and api["architecture"] == doc["architecture"]


def test_experiments_values_equal_cli(smoke: tuple[Path, str]) -> None:
    root, eid = smoke
    os.chdir(root)
    c = _client(root)
    cli = runner.invoke(cli_app, ["experiment", "list", "--config", "config/e2e.yaml"])
    assert cli.exit_code == 0, cli.output
    row = c.get("/api/experiments", headers=H).json()["experiments"][0]
    line = next(ln for ln in cli.output.splitlines() if eid in ln)
    detail = ", ".join(f"{k}={v}" for k, v in sorted(row["runs"].items()))
    cells = line.split()
    assert cells[0] == row["experiment_id"] and row["state"] in cells
    assert row["created_at"] in line
    assert f"{row['runs_total']} ({detail})" in line
    show = runner.invoke(cli_app, ["experiment", "show", eid, "--config", "config/e2e.yaml"])
    d = c.get(f"/api/experiments/{eid}", headers=H).json()
    assert f"experiment: {eid}" in show.output and f"state: {d['state']}" in show.output
    assert d["manifest_hash"] in show.output and d["plan_hash"] in show.output
    assert f"events dir: {_rel(d['events_dir'], root)}" in show.output
