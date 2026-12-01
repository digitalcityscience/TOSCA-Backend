"""Generate the database schema documentation from the live schema.

Run it in the dev container (the repository is mounted at /app, so the
outputs land in the checkout):

    make docs-schema

or by hand, with the dev stack up:

    docker compose --env-file .env.development -f docker-compose-dev.yml \
        exec -T django uv run python scripts/generate_schema_docs.py

Outputs (never edit them by hand; the output has no timestamps, so a rerun
without schema changes produces no diff):

    docs/architecture/tosca-schema-archimate.xml   ArchiMate Open Exchange model
    docs/visuals/database-schema.html              interactive schema explorer

Source: Django model metadata (apps, model names, verbose names, relations)
plus PostgreSQL introspection for column order, real column types, NULL, PK
and UNIQUE. Only tables of the application schema are included. Schema
metadata only: no row data, no settings, no credentials.
"""

import json
import math
import os
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "tosca_api.settings.development")

import django  # noqa: E402

django.setup()

from django.apps import apps  # noqa: E402
from django.db import connection  # noqa: E402

XML_OUT = ROOT / "docs/architecture/tosca-schema-archimate.xml"
HTML_OUT = ROOT / "docs/visuals/database-schema.html"
SYSTEM_TABLES = {"geometry_columns", "spatial_ref_sys", "geography_columns"}
NO_MODEL_APP = "no_model"  # tables that exist in the database without a Django model


# ----------------------------------------------------------------- read schema
def read_schema():
    cur = connection.cursor()
    cur.execute("SELECT current_schema()")
    schema = cur.fetchone()[0]
    cur.execute(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = %s AND table_type = 'BASE TABLE'",
        [schema],
    )
    db_tables = {r[0] for r in cur.fetchall()} - SYSTEM_TABLES

    cur.execute(
        """
        SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY c.relname, a.attnum
        """,
        [schema],
    )
    columns = {}
    for table, col, typ, notnull in cur.fetchall():
        if table in db_tables:
            columns.setdefault(table, []).append((col, typ, not notnull))

    # single-column PRIMARY KEY (p) and UNIQUE (u) constraints
    cur.execute(
        """
        SELECT c.relname, a.attname, k.contype
        FROM pg_constraint k
        JOIN pg_class c ON c.oid = k.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.conkey[1]
        WHERE n.nspname = %s AND k.contype IN ('p', 'u') AND array_length(k.conkey, 1) = 1
        """,
        [schema],
    )
    keys = {(t, c): kind for t, c, kind in cur.fetchall()}

    # Django metadata: app, model, verbose name, foreign keys
    meta = {}
    for model in apps.get_models(include_auto_created=True):
        opts = model._meta
        if opts.proxy or opts.db_table not in db_tables:
            continue
        doc = (model.__doc__ or "").strip().splitlines()
        doc = doc[0].strip() if doc and not doc[0].startswith(model.__name__ + "(") else ""
        fks = {}
        for f in opts.local_fields:
            if f.remote_field is not None:
                fks[f.column] = f.remote_field.model._meta.concrete_model._meta.db_table
        meta[opts.db_table] = {
            "app": opts.app_label,
            "model": opts.object_name,
            "verbose": str(opts.verbose_name),
            "doc": doc,
            "fks": fks,
        }

    tables = {}
    for name in sorted(db_tables):
        m = meta.get(name, {"app": NO_MODEL_APP, "model": "", "verbose": "", "doc": "", "fks": {}})
        cols = []
        for col, typ, null in columns[name]:
            kind = keys.get((name, col))
            cols.append(
                {
                    "name": col,
                    "type": typ,
                    "null": null,
                    "pk": kind == "p",
                    "unique": kind == "u",
                    "fk": m["fks"].get(col),
                }
            )
        tables[name] = {k: m[k] for k in ("app", "model", "verbose", "doc")} | {"columns": cols}
    app_tables = {}
    for name, t in tables.items():
        app_tables.setdefault(t["app"], []).append(name)
    # biggest apps first, then by name: a stable order that also drives the layout
    app_order = sorted(app_tables, key=lambda a: (-len(app_tables[a]), a))
    return {
        "schema": schema,
        "apps": [{"label": a, "tables": sorted(app_tables[a])} for a in app_order],
        "tables": tables,
    }


# ------------------------------------------------------------------ ArchiMate
def col_line(c):
    parts = [c["name"], c["type"]]
    if c["pk"]:
        parts.append("PK")
    if c["unique"]:
        parts.append("UNIQUE")
    if c["null"]:
        parts.append("NULL")
    if c["fk"]:
        parts.append("-> " + c["fk"])
    return " ".join(parts)


def grid(n):
    """Columns and rows of the tables inside an app box."""
    cols = math.ceil(math.sqrt(n))
    return cols, math.ceil(n / cols)


def build_xml(d):
    e = escape
    tables, schema = d["tables"], d["schema"]
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<model xmlns="http://www.opengroup.org/xsd/archimate/3.0/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"',
        '  xsi:schemaLocation="http://www.opengroup.org/xsd/archimate/3.0/ http://www.opengroup.org/xsd/archimate/3.1/archimate3_Diagram.xsd"',
        '  identifier="id-tosca-schema">',
        '  <name xml:lang="en">TOSCA database schema</name>',
        f'  <documentation xml:lang="en">PostgreSQL {e(schema)}: {len(tables)} tables. Generated from the live database.</documentation>',
        "  <elements>",
    ]
    for app in d["apps"]:
        a, n = app["label"], len(app["tables"])
        kind = "Tables without a Django model" if a == NO_MODEL_APP else f"Django app {a}"
        out.append(
            f'    <element identifier="id-app-{a}" xsi:type="ApplicationComponent"><name xml:lang="en">{a}</name>'
            f'<documentation xml:lang="en">{kind}: {n} {"table" if n == 1 else "tables"} in {e(schema)}</documentation></element>'
        )
        for t in app["tables"]:
            doc = "\n".join(col_line(c) for c in tables[t]["columns"])
            out.append(
                f'    <element identifier="id-tbl-{t}" xsi:type="DataObject"><name xml:lang="en">{t}</name>'
                f'<documentation xml:lang="en">{e(doc)}</documentation></element>'
            )
    out += ["  </elements>", "  <relationships>"]
    drawn = []  # foreign keys that become connections in the view
    for app in d["apps"]:
        for t in app["tables"]:
            out.append(
                f'    <relationship identifier="id-acc-{t}" source="id-app-{app["label"]}" target="id-tbl-{t}" '
                'xsi:type="Access" accessType="ReadWrite"/>'
            )
            for c in tables[t]["columns"]:
                if c["fk"]:
                    out.append(
                        f'    <relationship identifier="id-fk-{t}-{c["name"]}" source="id-tbl-{t}" target="id-tbl-{c["fk"]}" '
                        f'xsi:type="Association" isDirected="true"><name xml:lang="en">{c["name"]}</name></relationship>'
                    )
                    if c["fk"] != "auth_user":
                        drawn.append((t, c["name"], c["fk"]))
    out += [
        "  </relationships>",
        "  <views>",
        "    <diagrams>",
        '      <view identifier="id-view-schema" xsi:type="Diagram">',
        f'        <name xml:lang="en">Data model ({e(schema)})</name>',
        '        <documentation xml:lang="en">Tables grouped by Django app. Foreign keys to auth_user exist in the model but are not drawn.</documentation>',
    ]
    # shelf layout: apps left to right, wrap at MAX_W
    max_w, gap, x, y, row_h = 2250, 60, 0, 0, 0
    for app in d["apps"]:
        n = len(app["tables"])
        cols, rows = grid(n)
        w, h = 230 * cols + 20, 75 * rows + 40
        if x and x + w > max_w:
            x, y, row_h = 0, y + row_h + gap, 0
        kids = "".join(
            f'<node identifier="id-n-{t}" elementRef="id-tbl-{t}" xsi:type="Element" '
            f'x="{x + 20 + (i % cols) * 230}" y="{y + 40 + (i // cols) * 75}" w="210" h="55"/>'
            for i, t in enumerate(app["tables"])
        )
        out.append(
            f'        <node identifier="id-n-app-{app["label"]}" elementRef="id-app-{app["label"]}" xsi:type="Element" '
            f'x="{x}" y="{y}" w="{w}" h="{h}">{kids}</node>'
        )
        x, row_h = x + w + gap, max(row_h, h)
    for t, col, target in drawn:
        out.append(
            f'        <connection identifier="id-c-{t}-{col}" relationshipRef="id-fk-{t}-{col}" xsi:type="Relationship" '
            f'source="id-n-{t}" target="id-n-{target}"/>'
        )
    out += ["      </view>", "    </diagrams>", "  </views>", "</model>", ""]
    return "\n".join(out)


# ------------------------------------------------------------------------ HTML
def build_html(d):
    # "<" escaped so the JSON can never close the script element
    data = json.dumps(d, sort_keys=True, separators=(",", ":")).replace("<", "\\u003c")
    return HTML_TEMPLATE.replace("/*__DATA__*/", data)


HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Database schema</title>
<style>
:root {
  --bg: #ffffff; --surface: #f6f7f8; --border: #d9dde2;
  --text: #1c2024; --text-secondary: #5f6b76; --accent: #0f766e;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #14171a; --surface: #1d2226; --border: #343b42;
    --text: #e8ebee; --text-secondary: #9aa5b1; --accent: #2dd4bf;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--bg); color: var(--text);
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  overflow-wrap: anywhere;
}
a { color: var(--accent); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
header, main { max-width: 1280px; margin: 0 auto; padding: 0 16px; }
h1 { font-size: 1.6rem; margin: 20px 0 4px; }
h2 { font-size: 1.2rem; margin: 0 0 4px; }
h3 { font-size: 1rem; margin: 20px 0 6px; }
.lead { margin: 0 0 16px; color: var(--text-secondary); }
.layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; padding-bottom: 32px; }
@media (min-width: 800px) { .layout { grid-template-columns: 300px minmax(0, 1fr); } }
nav { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px; }
nav input {
  width: 100%; padding: 8px; font: inherit; color: var(--text);
  background: var(--bg); border: 1px solid var(--border); border-radius: 6px;
}
.list { max-height: 40vh; overflow-y: auto; margin-top: 8px; }
@media (min-width: 800px) { .list { max-height: 70vh; } }
.list h3 { font-size: .8rem; text-transform: uppercase; letter-spacing: .04em; color: var(--text-secondary); margin: 12px 0 4px; }
.list ul { list-style: none; margin: 0; padding: 0; }
.list a { display: block; padding: 3px 6px; border-radius: 4px; text-decoration: none; color: var(--text); font-size: .9rem; }
.list a:hover { background: var(--border); }
.list a[aria-current="true"] { background: var(--accent); color: var(--bg); }
.panel { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 12px 16px; min-width: 0; }
.muted { color: var(--text-secondary); }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: .9rem; }
th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { color: var(--text-secondary); font-weight: 600; white-space: nowrap; }
code { font: .85rem ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.tag { display: inline-block; font-size: .75rem; padding: 0 6px; margin-right: 4px; border: 1px solid var(--border); border-radius: 4px; }
ul.refs { margin: 0; padding-left: 20px; }
.diagram { overflow: auto; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); }
.diagram svg { display: block; width: 100%; min-width: 720px; height: auto; }
.app-box { fill: none; stroke: var(--border); }
.app-label { fill: var(--text-secondary); font-size: 12px; font-weight: 600; }
.t-box { fill: var(--bg); stroke: var(--border); }
.t-label { fill: var(--text); font-size: 10.5px; }
a:hover .t-box, a:focus-visible .t-box { stroke: var(--accent); }
.sel .t-box { fill: var(--accent); stroke: var(--accent); }
.sel .t-label { fill: var(--bg); }
.rel .t-box { stroke: var(--accent); stroke-width: 2; }
.edge { stroke: var(--text-secondary); stroke-width: 1; opacity: .12; fill: none; }
.edge.hot { stroke: var(--accent); stroke-width: 2; opacity: 1; }
</style>
</head>
<body>
<header>
<h1>Database schema</h1>
<p class="lead">Every table of the TOSCA application schema, grouped by Django app, with its columns, keys and references.</p>
</header>
<main>
<div class="layout">
  <nav aria-label="Tables">
    <label for="q" class="muted">Search tables or columns</label>
    <input id="q" type="search" autocomplete="off" placeholder="for example layer or created_by">
    <p id="count" class="muted" aria-live="polite" style="margin:6px 0 0"></p>
    <div id="list" class="list"></div>
  </nav>
  <div>
    <section id="detail" class="panel" aria-live="polite"></section>
    <h3 id="dg-title">Overview</h3>
    <p class="muted" style="margin:0 0 6px">Apps and their tables. Select a table to highlight its foreign keys.</p>
    <div id="diagram" class="diagram"></div>
  </div>
</div>
</main>
<script type="application/json" id="schema-data">/*__DATA__*/</script>
<script>
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("schema-data").textContent);
  var T = D.tables;
  var NS = "http://www.w3.org/2000/svg";
  var incoming = {};
  Object.keys(T).forEach(function (t) {
    T[t].columns.forEach(function (c) {
      if (c.fk) { (incoming[c.fk] = incoming[c.fk] || []).push({ table: t, column: c.name }); }
    });
  });

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) { e.textContent = text; }
    return e;
  }
  function link(t) { return el("a", { href: "#table=" + encodeURIComponent(t) }, t); }
  function selected() {
    var m = /^#table=(.+)$/.exec(location.hash);
    var t = m ? decodeURIComponent(m[1]) : "";
    return T[t] ? t : "";
  }

  // ---- left list
  function renderList() {
    var q = document.getElementById("q").value.trim().toLowerCase();
    var sel = selected(), box = document.getElementById("list"), n = 0;
    box.textContent = "";
    D.apps.forEach(function (app) {
      var names = app.tables.filter(function (t) {
        return !q || t.indexOf(q) >= 0 || T[t].columns.some(function (c) { return c.name.toLowerCase().indexOf(q) >= 0; });
      });
      if (!names.length) { return; }
      n += names.length;
      box.appendChild(el("h3", {}, app.label + " (" + names.length + ")"));
      var ul = el("ul");
      names.forEach(function (t) {
        var li = el("li"), a = link(t);
        if (t === sel) { a.setAttribute("aria-current", "true"); }
        li.appendChild(a); ul.appendChild(li);
      });
      box.appendChild(ul);
    });
    document.getElementById("count").textContent = n + " of " + Object.keys(T).length + " tables";
  }

  // ---- detail
  function renderDetail() {
    var t = selected(), box = document.getElementById("detail");
    box.textContent = "";
    if (!t) {
      box.appendChild(el("p", { "class": "muted", style: "margin:0" },
        Object.keys(T).length + " tables in schema " + D.schema + ". Pick one from the list or the diagram."));
      return;
    }
    var info = T[t];
    box.appendChild(el("h2", {}, t));
    var sub = "App " + info.app + (info.model ? ", model " + info.model : ", no Django model");
    if (info.verbose) { sub += " (" + info.verbose + ")"; }
    box.appendChild(el("p", { "class": "muted", style: "margin:0" }, sub));
    if (info.doc) { box.appendChild(el("p", { style: "margin:6px 0 0" }, info.doc)); }

    box.appendChild(el("h3", {}, "Columns (" + info.columns.length + ")"));
    var wrap = el("div", { "class": "scroll" }), tb = el("table");
    var head = el("tr");
    ["Column", "Type", "Null", "Keys"].forEach(function (h) { head.appendChild(el("th", { scope: "col" }, h)); });
    tb.appendChild(head);
    info.columns.forEach(function (c) {
      var tr = el("tr"), keys = el("td");
      tr.appendChild(el("td")).appendChild(el("code", {}, c.name));
      tr.appendChild(el("td")).appendChild(el("code", {}, c.type));
      tr.appendChild(el("td", {}, c.null ? "yes" : "no"));
      if (c.pk) { keys.appendChild(el("span", { "class": "tag" }, "PK")); }
      if (c.unique) { keys.appendChild(el("span", { "class": "tag" }, "UNIQUE")); }
      if (c.fk) {
        keys.appendChild(el("span", { "class": "tag" }, "FK"));
        keys.appendChild(link(c.fk));
      }
      tr.appendChild(keys); tb.appendChild(tr);
    });
    wrap.appendChild(tb); box.appendChild(wrap);

    var refs = incoming[t] || [];
    box.appendChild(el("h3", {}, "Referenced by (" + refs.length + ")"));
    if (!refs.length) { box.appendChild(el("p", { "class": "muted", style: "margin:0" }, "No table references this one.")); return; }
    var ul = el("ul", { "class": "refs" });
    refs.slice().sort(function (a, b) { return (a.table + a.column).localeCompare(b.table + b.column); })
      .forEach(function (r) {
        var li = el("li");
        li.appendChild(link(r.table));
        li.appendChild(el("code", {}, "." + r.column));
        ul.appendChild(li);
      });
    box.appendChild(ul);
  }

  // ---- diagram (apps in rows, tables in a grid inside each app)
  var BW = 190, BH = 26, GAP = 8, PAD = 12, HEAD = 26, AGAP = 20, MAXW = 1500;
  var pos = null, size = null;
  function layout() {
    var x = 0, y = 0, rowH = 0, maxX = 0;
    pos = {}; size = { apps: [] };
    D.apps.forEach(function (app) {
      var n = app.tables.length, cols = Math.ceil(Math.sqrt(n)), rows = Math.ceil(n / cols);
      var w = cols * (BW + GAP) - GAP + 2 * PAD, h = HEAD + rows * (BH + GAP) - GAP + PAD;
      if (x && x + w > MAXW) { x = 0; y += rowH + AGAP; rowH = 0; }
      size.apps.push({ label: app.label, x: x, y: y, w: w, h: h });
      app.tables.forEach(function (t, i) {
        pos[t] = { x: x + PAD + (i % cols) * (BW + GAP), y: y + HEAD + Math.floor(i / cols) * (BH + GAP) };
      });
      x += w + AGAP; rowH = Math.max(rowH, h); maxX = Math.max(maxX, x - AGAP);
    });
    size.w = maxX; size.h = y + rowH;
  }
  function s(tag, attrs, text) {
    var e = document.createElementNS(NS, tag);
    Object.keys(attrs || {}).forEach(function (k) { e.setAttribute(k, attrs[k]); });
    if (text != null) { e.textContent = text; }
    return e;
  }
  function center(t) { return [pos[t].x + BW / 2, pos[t].y + BH / 2]; }
  function renderDiagram() {
    if (!pos) { layout(); }
    var sel = selected(), related = {};
    var svg = s("svg", { viewBox: "0 0 " + size.w + " " + size.h, role: "group", "aria-label": "Tables grouped by app" });
    size.apps.forEach(function (a) {
      svg.appendChild(s("rect", { "class": "app-box", x: a.x, y: a.y, width: a.w, height: a.h, rx: 8 }));
      svg.appendChild(s("text", { "class": "app-label", x: a.x + PAD, y: a.y + 17 }, a.label));
    });
    var edges = s("g");
    Object.keys(T).forEach(function (t) {
      T[t].columns.forEach(function (c) {
        if (!c.fk || !pos[c.fk]) { return; }
        var hot = sel && (t === sel || c.fk === sel);
        if (hot) { related[t] = related[c.fk] = true; }
        var a = center(t), b = center(c.fk);
        var e = s("line", { "class": "edge" + (hot ? " hot" : ""), x1: a[0], y1: a[1], x2: b[0], y2: b[1] });
        if (hot) { edges.appendChild(e); } else { edges.insertBefore(e, edges.firstChild); }
      });
    });
    svg.appendChild(edges);
    Object.keys(pos).forEach(function (t) {
      var cls = t === sel ? "sel" : related[t] ? "rel" : "";
      var a = s("a", { href: "#table=" + encodeURIComponent(t), "class": cls, tabindex: "0" });
      a.appendChild(s("title", {}, t));
      a.appendChild(s("rect", { "class": "t-box", x: pos[t].x, y: pos[t].y, width: BW, height: BH, rx: 4 }));
      var label = t.length > 30 ? t.slice(0, 29) + "…" : t;
      a.appendChild(s("text", { "class": "t-label", x: pos[t].x + 8, y: pos[t].y + 17 }, label));
      svg.appendChild(a);
    });
    var box = document.getElementById("diagram");
    box.textContent = ""; box.appendChild(svg);
  }

  function render() {
    renderList(); renderDetail(); renderDiagram();
    var t = selected();
    document.title = t ? t + " - Database schema" : "Database schema";
  }
  document.getElementById("q").addEventListener("input", renderList);
  document.getElementById("q").addEventListener("keydown", function (e) {
    if (e.key === "Escape") { this.value = ""; renderList(); }
  });
  window.addEventListener("hashchange", render);
  render();
})();
</script>
</body>
</html>
"""


def main():
    d = read_schema()
    XML_OUT.write_text(build_xml(d), encoding="utf-8")
    HTML_OUT.parent.mkdir(parents=True, exist_ok=True)
    HTML_OUT.write_text(build_html(d), encoding="utf-8")
    cols = sum(len(t["columns"]) for t in d["tables"].values())
    print(f"{len(d['tables'])} tables, {cols} columns, {len(d['apps'])} apps in schema {d['schema']}")
    print(f"wrote {XML_OUT.relative_to(ROOT)} and {HTML_OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
