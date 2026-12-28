"""Static self-contained HTML dashboard (Requirements 15.1, 15.9, 15.10).

The page is one file: CSS, JavaScript and the report data are inlined. It makes no external
request (no ``src``/``href`` to other origins, no fonts, no CDN, no fetch). Filters by
experiment, family, domain, model and status run in the browser over the embedded run rows.
All values are inserted with ``textContent``, never ``innerHTML``, so stored text cannot inject
markup. Mock results carry a visible banner and a per-run fictitious flag.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from cli_agentic_society.reports.builder import FICTITIOUS_BANNER

FILTER_FIELDS = ("experiment_id", "family", "domain", "model", "status")


def _embed(data: Any) -> str:
    """JSON safe to place inside a ``<script>`` element."""
    text = json.dumps(data, sort_keys=True, ensure_ascii=True)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_dashboard(report: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> str:
    """Return the dashboard HTML for ``report`` and its per-run ``rows``."""
    banner = report.get("banner") or (FICTITIOUS_BANNER if report.get("fictitious") else None)
    payload = {"report": report, "rows": list(rows), "banner": banner}
    banner_html = (
        '<div id="banner" class="banner" role="alert"></div>' if banner else ""
    )
    return (
        _TEMPLATE.replace("__BANNER__", banner_html).replace("__DATA__", _embed(payload))
    )


_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
 content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>CAS dashboard</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;padding:1rem;color:#1b1b1b}
.banner{background:#b00020;color:#fff;font-weight:bold;padding:.75rem 1rem;margin:-1rem -1rem 1rem}
fieldset{display:flex;gap:1rem;flex-wrap:wrap;margin-bottom:1rem}
label{display:flex;flex-direction:column;font-size:.85rem}
table{border-collapse:collapse;margin:.5rem 0 1rem;font-size:.85rem}
th,td{border:1px solid #bbb;padding:.2rem .5rem;text-align:left}
th{background:#eee}
.kpis{display:flex;gap:1rem;flex-wrap:wrap}
.kpi{border:1px solid #bbb;padding:.4rem .8rem}
.fict{color:#b00020;font-weight:bold}
pre{background:#f6f6f6;padding:.5rem;overflow:auto;max-height:20rem}
</style>
</head>
<body>
__BANNER__
<h1>CAS experiment dashboard</h1>
<p id="meta"></p>
<fieldset id="filters"><legend>Filters</legend></fieldset>
<h2>Summary</h2>
<div class="kpis" id="kpis"></div>
<h2>Architectures</h2>
<table id="archs"></table>
<h2>Runs</h2>
<table id="runs"></table>
<h2>Report sections</h2>
<div id="sections"></div>
<script type="application/json" id="cas-data">__DATA__</script>
<script>
(function () {
"use strict";
var DATA = JSON.parse(document.getElementById("cas-data").textContent);
var ROWS = DATA.rows, REPORT = DATA.report;
var FIELDS = ["experiment_id", "family", "domain", "model", "status"];
var LABELS = {experiment_id: "Experiment", family: "Family", domain: "Domain",
              model: "Model", status: "Status"};
var selected = {};
function el(tag, text, cls) {
  var e = document.createElement(tag);
  if (text !== undefined && text !== null) e.textContent = String(text);
  if (cls) e.className = cls;
  return e;
}
function show(v) { return v === null || v === undefined ? "n/a" : v; }
function pct(v) { return v === null || v === undefined ? "n/a" : (v * 100).toFixed(1) + "%"; }
function ci(v) { return v ? "[" + pct(v[0]) + ", " + pct(v[1]) + "]" : "n/a"; }
function uniq(field) {
  var s = {};
  ROWS.forEach(function (r) { s[show(r[field])] = true; });
  return Object.keys(s).sort();
}
function match(r) {
  return FIELDS.every(function (f) {
    return !selected[f] || String(show(r[f])) === selected[f];
  });
}
function fill(table, head, body) {
  table.textContent = "";
  var tr = el("tr");
  head.forEach(function (h) { tr.appendChild(el("th", h)); });
  table.appendChild(tr);
  body.forEach(function (row) {
    var t = el("tr");
    row.forEach(function (c) { t.appendChild(el("td", show(c))); });
    table.appendChild(t);
  });
}
function render() {
  var rows = ROWS.filter(match);
  var counts = {success: 0, failure: 0, timeout: 0, missing: 0};
  rows.forEach(function (r) { counts[r.class] = (counts[r.class] || 0) + 1; });
  var kp = document.getElementById("kpis");
  kp.textContent = "";
  var items = [["Expected tasks", rows.length], ["Successes", counts.success],
    ["Failures", counts.failure], ["Timeouts", counts.timeout], ["Missing", counts.missing],
    ["Success rate", rows.length ? pct(counts.success / rows.length) : "n/a"]];
  items.forEach(function (i) {
    var k = el("div", null, "kpi");
    k.appendChild(el("div", i[0]));
    k.appendChild(el("strong", i[1]));
    kp.appendChild(k);
  });
  var archs = ((REPORT.performance || {}).by_architecture || []).filter(function (a) {
    return ["experiment_id", "family", "model"].every(function (f) {
      return !selected[f] || String(show(a[f])) === selected[f];
    });
  });
  fill(document.getElementById("archs"),
    ["Experiment", "Architecture", "Family", "Model", "Expected", "Success", "Failure",
     "Timeout", "Missing", "Success rate", "IC95", "Mean score"],
    archs.map(function (a) {
      return [a.experiment_id, a.architecture_id, a.family, a.model, a.expected_tasks,
        a.successes, a.failures, a.timeouts, a.missing, pct(a.success_rate),
        ci(a.success_rate_ic95), a.mean_score === null ? null : Number(a.mean_score).toFixed(3)];
    }));
  fill(document.getElementById("runs"),
    ["Run", "Experiment", "Family", "Domain", "Model", "State", "Status", "Score",
     "Duration (ms)", "Data"],
    rows.map(function (r) {
      return [r.run_id, r.experiment_id, r.family, r.domain, r.model, r.state, r.class,
        r.score, r.duration_ms, r.fictitious ? "FICTITIOUS" : "real"];
    }));
}
function init() {
  if (DATA.banner) document.getElementById("banner").textContent = DATA.banner;
  var ids = (REPORT.experiments || []).map(function (e) { return e.experiment_id; });
  document.getElementById("meta").textContent = "Generated " + show(REPORT.generated_at) +
    " | experiments: " + (ids.join(", ") || "none") + " | schema " + show(REPORT.schema_version);
  var box = document.getElementById("filters");
  FIELDS.forEach(function (f) {
    var l = el("label", LABELS[f]);
    var s = el("select");
    s.id = "filter-" + f;
    s.appendChild(el("option", "All")).value = "";
    uniq(f).forEach(function (v) { s.appendChild(el("option", v)).value = v; });
    s.addEventListener("change", function () { selected[f] = s.value; render(); });
    l.appendChild(s);
    box.appendChild(l);
  });
  var sec = document.getElementById("sections");
  ["costs", "latency", "pareto", "topology", "agent_activity", "communication_graph", "gantt",
   "swarm_evolution", "search", "governance"].forEach(function (k) {
    if (!(k in REPORT)) return;
    var d = el("details");
    d.appendChild(el("summary", k));
    d.appendChild(el("pre", JSON.stringify(REPORT[k], null, 2)));
    sec.appendChild(d);
  });
  render();
}
init();
})();
</script>
</body>
</html>
"""  # noqa: E501
