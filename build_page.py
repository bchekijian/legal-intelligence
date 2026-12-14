#!/usr/bin/env python3
"""
build_page.py: rebuild the explorer page (docs/index.html).

    python3 build_page.py

Reads:
  mdls.json                       the mass torts tracked
  litigation_info.json            background on each one
  data/results/<mdl>.json         plaintiff leadership maps (from leadership.py)
  data/results/defense_*.json     defense counsel maps (from export_defense.py)

Everything is embedded in one static page, so it works on GitHub Pages with
no server and no API token.
"""

import glob
import json
import os
import re

SUFFIXES = {"llp", "llc", "pc", "pa", "pllc", "lllp", "apc", "ltd", "inc",
            "esqs", "esq", "lpa", "plc", "chtd", "sc"}
KEEP_UPPER = {"LLP", "LLC", "PC", "P.C.", "PA", "P.A.", "PLLC", "LLLP", "APC",
              "L.L.C.", "L.L.P.", "LPA", "BD", "MG+M", "II", "III"}


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("&", " ")).strip("-")


def firm_key(name):
    n = name.lower().replace("&", " and ")
    n = re.sub(r"\(.*?\)", " ", n)
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    w = n.split()
    if w and w[0] == "the":
        w = w[1:]
    while w and w[-1] in SUFFIXES:
        w = w[:-1]
    return "-".join(w) or slugify(name)


def clean_name(name):
    """Readable display name: fix ALL CAPS, 'and' -> '&', drop location notes."""
    s = re.sub(r"\s*\([^)]*\)\s*$", "", name.strip())
    s = re.sub(r"\s+-\s+[A-Za-z .,]+$", "", s)
    s = re.sub(r",?\s*ESQS?\.?$", "", s, flags=re.I)
    letters = [c for c in s if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        out = []
        for word in s.split():
            core = word.strip(",.")
            if core.upper() in KEEP_UPPER or word.upper() in KEEP_UPPER:
                out.append(word.upper())
            elif word.lower() in ("and", "of", "the") and out:
                out.append(word.lower())
            elif "'" in word:
                out.append("'".join(p.capitalize() for p in word.split("'")))
            else:
                out.append(word.capitalize())
        s = " ".join(out)
    if " and " in s and "&" not in s and "," not in s:
        s = s.replace(" and ", " & ")
    return s.strip(" ,")


ALIASES = {}


def load_aliases():
    data = load_json("firm_aliases.json", {})
    for canon, variants in data.items():
        if canon.startswith("_"):
            continue
        for v in [canon] + list(variants):
            ALIASES[firm_key(v)] = canon


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def insights(litigations, companies, firms):
    """Patterns across everything mapped. Each list is empty until its data exists."""
    out = {}

    # 1. Lifecycle: share of all cases ever filed that are already resolved
    life = []
    for l in litigations:
        if l["pending"] and l["total"]:
            resolved = 1 - l["pending"] / l["total"]
            stage = ("Mostly open" if resolved < 0.10 else
                     "Partly resolved" if resolved < 0.40 else "Winding down")
            life.append({"slug": l["slug"], "resolved": round(resolved * 100, 1),
                         "new": l["total"] - l["pending"], "stage": stage})
    life.sort(key=lambda x: x["resolved"])
    out["lifecycle"] = life

    # 2. Cases by sector
    sectors = {}
    for l in litigations:
        sectors[l["sector"]] = sectors.get(l["sector"], 0) + (l["pending"] or 0)
    out["sectors"] = sorted(([k, v] for k, v in sectors.items()), key=lambda kv: -kv[1])

    # 3. Plaintiff firms with leadership in more than one MDL
    power = [f for f in firms.values() if len({x["mdl"] for x in f["leadership"]}) > 1]
    power.sort(key=lambda f: (-len(f["leadership"]), f["name"]))
    out["power_players"] = [{"firm": f["key"], "mdls": [x["mdl"] for x in f["leadership"]],
                             "lead": sum(1 for x in f["leadership"] if "lead" in x["roles"])} for f in power]

    # 4. How concentrated each company's defense work is
    conc = []
    for c in companies.values():
        d = c.get("defense")
        if not d or not d["firms"]:
            continue
        top = d["firms"][0]
        share = round(100 * top["cases"] / d["cases"])
        label = ("Small sample" if d["cases"] < 5 else
                 "Locked in" if share >= 50 else "Concentrated" if share >= 25 else "Open field")
        conc.append({"company": c["slug"], "top": top["firm"], "share": share,
                     "firms": len(d["firms"]), "cases": d["cases"], "label": label})
    conc.sort(key=lambda x: (x["label"] == "Small sample", x["share"]))
    out["concentration"] = conc

    # 5. Defense firms working for more than one mapped company
    def reach(f):
        return len(f["defense"]) + len({x["mdl"] for x in f["defense_leadership"]})
    multi = [f for f in firms.values() if reach(f) > 1]
    multi.sort(key=lambda f: (-reach(f), f["name"]))
    out["defense_networks"] = [{"firm": f["key"], "companies": [x["company"] for x in f["defense"]],
                                "mdls": sorted({x["mdl"] for x in f["defense_leadership"]}),
                                "cases": sum(x["cases"] or 0 for x in f["defense"])} for f in multi]

    # 6. Firms that show up on both sides
    out["both_sides"] = [f["key"] for f in firms.values()
                         if (f["defense"] or f["defense_leadership"]) and f["leadership"]]
    return out


def build_data():
    mdls = {k: v for k, v in load_json("mdls.json", {}).items() if not k.startswith("_")}
    info = {k: v for k, v in load_json("litigation_info.json", {}).items() if not k.startswith("_")}

    firms = {}   # key -> {name, defense: [...], leadership: [...]}

    load_aliases()

    def firm(name):
        canon = ALIASES.get(firm_key(name))
        if canon:
            name = canon
        k = firm_key(name)
        if k not in firms:
            firms[k] = {"key": k, "name": clean_name(name), "defense": [], "leadership": [],
                        "defense_leadership": []}
        return firms[k]

    manual_def = load_json("data/manual_defense.json", {})
    manual_lead = {k: v for k, v in load_json("data/manual_leadership.json", {}).items()
                   if not k.startswith("_")}
    litigations = []
    for slug, m in mdls.items():
        inf = info.get(slug, {})
        entry = {
            "slug": slug, "name": m["name"], "mdl": m["mdl"], "pending": m.get("pending"),
            "total": m.get("total"), "judge": m.get("judge", ""), "court": m.get("court", ""),
            "sector": inf.get("sector", "Other"), "summary": inf.get("summary", ""),
            "defendants": [{"name": d, "slug": slugify(d)} for d in inf.get("defendants", [])],
            "leadership": None,
        }
        lead = load_json(f"data/results/{slug}.json")
        manual = manual_lead.get(slug)
        if not lead and manual:
            roles, seen = {}, set()
            for role, names in manual["roles"].items():
                for name in names:
                    fr = firm(name)
                    roles.setdefault(role, []).append(fr["key"])
                    prev = next((x for x in fr["leadership"] if x["mdl"] == slug), None)
                    if prev:
                        prev["roles"].append(role)
                    else:
                        fr["leadership"].append({"mdl": slug, "roles": [role]})
                    seen.add(fr["key"])
            entry["leadership"] = {"case": manual["source"], "url": manual["url"], "opened": "",
                                   "roles": roles, "count": len(seen), "from": "court order"}
        if lead:
            roles = {}
            seen = set()
            for f in lead["firms"].values():
                fr = firm(f["display"])
                if fr["key"] in seen:
                    continue
                seen.add(fr["key"])
                for r in f["roles"]:
                    roles.setdefault(r, []).append(fr["key"])
                fr["leadership"].append({"mdl": slug, "roles": f["roles"]})
            entry["leadership"] = {
                "case": lead["docket"]["case"], "opened": lead["docket"]["date"],
                "roles": roles, "count": len(seen),
            }
        dl = manual_def.get("mdl_defense_leadership", {}).get(slug)
        if dl:
            droles = {}
            for role, names in dl["roles"].items():
                for name in names:
                    fr = firm(name)
                    droles.setdefault(role, []).append(fr["key"])
                    fr["defense_leadership"].append({"mdl": slug, "roles": [role], "note": dl.get("note", "")})
            entry["defense_leadership"] = {"roles": droles, "source": dl["source"], "url": dl["url"],
                                           "note": dl.get("note", "")}
        litigations.append(entry)
    litigations.sort(key=lambda e: -(e["pending"] or 0))

    companies = {}
    for e in litigations:
        for d in e["defendants"]:
            c = companies.setdefault(d["slug"], {"slug": d["slug"], "name": d["name"],
                                                 "mdls": [], "defense": None})
            c["mdls"].append(e["slug"])

    for path in sorted(glob.glob("data/results/defense_*.json")):
        d = load_json(path)
        slug = slugify(d["party"])
        c = companies.setdefault(slug, {"slug": slug, "name": d["party"], "mdls": [], "defense": None})
        rows = []
        merged = {}
        for row in d["firms"]:
            fr = firm(row["firm"])
            merged[fr["key"]] = merged.get(fr["key"], 0) + row["dockets"]
        for k, n in sorted(merged.items(), key=lambda kv: (-kv[1], firms[kv[0]]["name"].lower())):
            rows.append({"firm": k, "cases": n})
            firms[k]["defense"].append({"company": slug, "cases": n})
        c["defense"] = {"cases": d["dockets"], "note": d.get("note", ""), "firms": rows}

    for name, md in manual_def.get("companies", {}).items():
        slug = slugify(name)
        c = companies.setdefault(slug, {"slug": slug, "name": name, "mdls": [], "defense": None})
        if c.get("defense"):
            continue  # tool data wins
        keys = []
        for fname in md["firms"]:
            fr = firm(fname)
            keys.append(fr["key"])
            fr["defense"].append({"company": slug, "cases": None})
        c["defense_manual"] = {"firms": keys, "source": md["source"], "url": md["url"]}

    as_of = max((m.get("as_of", "") for m in mdls.values()), default="")
    watch = load_json("litigation_info.json", {}).get("_watchlist", [])
    return {
        "litigations": litigations,
        "companies": companies,
        "firms": firms,
        "watchlist": watch,
        "as_of": as_of,
        "insights": insights(litigations, companies, firms),
        "stats": {
            "tracked": len(litigations),
            "pending": sum(e["pending"] or 0 for e in litigations),
            "mapped": sum(1 for e in litigations if e["leadership"]),
            "defense": sum(1 for c in companies.values() if c.get("defense") or c.get("defense_manual")),
            "firms": len(firms),
        },
    }


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Litigation Intelligence</title>
<style>
  :root { --ink:#15202b; --muted:#5d6876; --line:#e2e5e9; --bg:#f6f6f3; --card:#fff;
          --accent:#1f4e79; --accent-soft:#e8eef5; --gold:#a9792b; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }
  a { color:var(--accent); text-decoration:none; }
  a:hover { text-decoration:underline; }
  header { background:var(--ink); color:#fff; }
  .bar-in { max-width:1040px; margin:0 auto; padding:18px 24px; display:flex; align-items:center; gap:24px; }
  .brand { font-family:Georgia,"Times New Roman",serif; font-size:21px; color:#fff; white-space:nowrap; }
  .brand:hover { text-decoration:none; }
  .nav a { color:#c9d3dd; margin-right:16px; font-size:14px; }
  .nav a:hover { color:#fff; }
  .search { position:relative; flex:1; max-width:460px; margin-left:auto; }
  .ins { display:grid; grid-template-columns:repeat(3,1fr); gap:14px; margin-bottom:30px; }
  .ins .mini b { display:block; font-size:15px; margin-bottom:4px; }
  .empty-note { color:var(--muted); font-size:14px; font-style:italic; }
  .tag { font-size:11px; padding:2px 8px; border-radius:4px; font-weight:600; white-space:nowrap; }
  .tag.lock { background:#f8e3e3; color:#9b2c2c; } .tag.conc { background:#f6eedf; color:#a9792b; } .tag.open { background:#e3f1e6; color:#2f6b3a; }
  .tag.fill { background:#e8eef5; color:#1f4e79; } .tag.mat { background:#f6eedf; color:#a9792b; } .tag.wind { background:#eceff2; color:#5d6876; }
  .search input { width:100%; padding:10px 14px; border-radius:6px; border:1px solid #33404d;
                  background:#1f2c39; color:#fff; font-size:15px; }
  .search input::placeholder { color:#93a0ad; }
  .results { position:absolute; top:44px; left:0; right:0; background:#fff; color:var(--ink);
             border:1px solid var(--line); border-radius:6px; box-shadow:0 8px 24px rgba(0,0,0,.12);
             max-height:420px; overflow:auto; z-index:10; display:none; }
  .results a { display:block; padding:9px 14px; color:var(--ink); border-bottom:1px solid var(--line); }
  .results a:hover, .results a.active { background:var(--accent-soft); text-decoration:none; }
  .results .kind { font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin-right:8px; }
  .results .empty { padding:12px 14px; color:var(--muted); }
  main { max-width:1040px; margin:0 auto; padding:32px 24px 64px; }
  h1 { font-family:Georgia,serif; font-weight:normal; font-size:32px; margin:0 0 6px; }
  h2 { font-family:Georgia,serif; font-weight:normal; font-size:24px; margin:0 0 12px; }
  h3 { font-size:13px; text-transform:uppercase; letter-spacing:.07em; color:var(--muted); margin:0 0 12px; }
  .lede { color:var(--muted); font-size:16px; max-width:720px; margin:0 0 26px; }
  .crumb { font-size:13px; color:var(--muted); margin-bottom:10px; }
  .stats { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:30px; }
  .stat { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:14px 16px; }
  .stat b { display:block; font-size:24px; }
  .stat span { font-size:12px; color:var(--muted); }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:24px; margin-bottom:22px; }
  .filters { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px; }
  .filters button { border:1px solid var(--line); background:#fff; border-radius:999px; padding:5px 12px;
                    font-size:13px; cursor:pointer; color:var(--ink); }
  .filters button.on { background:var(--accent); border-color:var(--accent); color:#fff; }
  table { width:100%; border-collapse:collapse; }
  th, td { text-align:left; padding:10px 10px; border-bottom:1px solid var(--line); font-size:14px; vertical-align:top; }
  th { font-size:11px; color:var(--muted); text-transform:uppercase; letter-spacing:.06em; font-weight:600; }
  tr.row { cursor:pointer; }
  tr.row:hover td { background:#fafbfc; }
  .num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
  .sub { color:var(--muted); font-size:13px; }
  .badge { display:inline-block; font-size:11px; padding:2px 8px; border-radius:4px; margin:2px 4px 2px 0;
           background:var(--accent-soft); color:var(--accent); font-weight:600; white-space:nowrap; }
  .badge.gold { background:#f6eedf; color:var(--gold); }
  .bar { height:8px; background:var(--accent); border-radius:2px; opacity:.85; }
  .barwrap { width:120px; display:inline-block; vertical-align:middle; margin-left:10px; background:#eef0f3; border-radius:2px; }
  .meta { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:14px 0 18px; }
  .meta div { font-size:19px; font-weight:600; }
  .meta span { display:block; font-size:12px; font-weight:normal; color:var(--muted); }
  .role { padding:14px 0; border-top:1px solid var(--line); }
  .role-name { font-weight:600; margin-bottom:8px; }
  .chips { display:flex; flex-wrap:wrap; gap:6px; }
  .chip { background:var(--accent-soft); border-radius:4px; padding:4px 10px; font-size:13px; color:var(--ink); }
  .chip:hover { background:#d9e3ee; text-decoration:none; }
  .grid2 { display:grid; grid-template-columns:repeat(2,1fr); gap:16px; }
  .mini { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:18px; display:block; color:var(--ink); }
  .mini:hover { border-color:var(--accent); text-decoration:none; }
  .mini .t { font-weight:600; }
  code { background:#eef0f3; padding:2px 6px; border-radius:4px; font-size:13px; }
  .note { background:#fbf8f1; border:1px solid #efe4cc; border-radius:8px; padding:14px 16px; font-size:14px; color:#5a4a2a; }
  footer { max-width:1040px; margin:0 auto; padding:0 24px 40px; color:var(--muted); font-size:13px; }
  @media (max-width:720px) { .stats, .meta { grid-template-columns:repeat(2,1fr); } .grid2 { grid-template-columns:1fr; }
    .bar-in { flex-wrap:wrap; } .search { max-width:none; } .hide-sm { display:none; } }
</style>
</head>
<body>
<header><div class="bar-in">
  <a class="brand" href="#/">Litigation Intelligence</a>
  <nav class="nav"><a href="#/">Landscape</a><a href="#/insights">Insights</a></nav>
  <div class="search">
    <input id="q" type="search" placeholder="Search a litigation, company or law firm…" autocomplete="off">
    <div class="results" id="results"></div>
  </div>
</div></header>
<main id="app"></main>
<footer>
  Data: <a href="https://www.courtlistener.com/">CourtListener</a> (Free Law Project) federal court records and JPML master dockets.
  Pending-case counts from the JPML report dated <span id="asof"></span>. The public archive is incomplete, so counsel counts are a floor, not a census.
  Built with Claude by Berj Chekijian.
</footer>
<script>
const DATA = __DATA__;
const L = Object.fromEntries(DATA.litigations.map(l => [l.slug, l]));
const C = DATA.companies, F = DATA.firms;
const ROLE = {lead:"Lead counsel", liaison:"Liaison counsel", executive:"Executive committee", steering:"Steering or advisory committee", settlement:"Counsel to co-leads and settlement counsel"};
const ROLE_ORDER = ["lead","settlement","liaison","executive","steering"];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = n => n == null ? "—" : n.toLocaleString("en-US");
const app = document.getElementById("app");
let sector = "All";

function firmLink(k) { return `<a class="chip" href="#/firm/${k}">${esc(F[k].name)}</a>`; }
function companyLink(d) { return C[d.slug] ? `<a href="#/company/${d.slug}">${esc(d.name)}</a>` : esc(d.name); }

function overview() {
  const s = DATA.stats;
  const sectors = ["All", ...new Set(DATA.litigations.map(l => l.sector))];
  const max = Math.max(...DATA.litigations.map(l => l.pending || 0));
  const rows = DATA.litigations.filter(l => sector === "All" || l.sector === sector).map(l => `
    <tr class="row" onclick="location.hash='#/mdl/${l.slug}'">
      <td><a href="#/mdl/${l.slug}"><b>${esc(l.name)}</b></a><div class="sub">MDL ${l.mdl}</div></td>
      <td class="hide-sm">${l.defendants.map(d => esc(d.name)).join(", ")}<div class="sub">${esc(l.sector)}</div></td>
      <td class="num">${fmt(l.pending)}<span class="barwrap hide-sm"><div class="bar" style="width:${Math.max(3, 100*(l.pending||0)/max)}%"></div></span></td>
      <td>${l.leadership ? '<span class="badge">Leadership mapped</span>' : ''}${(l.defense_leadership || l.defendants.some(d => C[d.slug] && (C[d.slug].defense || C[d.slug].defense_manual))) ? '<span class="badge gold">Defense mapped</span>' : ''}</td>
    </tr>`).join("");
  const defense = Object.values(C).filter(c => c.defense && c.defense.cases >= 5).map(c => {
    const top = c.defense.firms[0];
    return `<a class="mini" href="#/company/${c.slug}"><div class="t">Who defends ${esc(c.name)}</div>
      <div class="sub">${c.defense.firms.length} firms across ${c.defense.cases} cases</div>
      <div style="margin-top:8px">Top firm: <b>${esc(F[top.firm].name)}</b> (${top.cases} cases)</div></a>`;
  }).join("");
  const lead = DATA.litigations.filter(l => l.leadership).map(l => {
    const leads = (l.leadership.roles.lead || []).slice(0, 3).map(k => esc(F[k].name)).join(", ");
    return `<a class="mini" href="#/mdl/${l.slug}"><div class="t">${esc(l.name)} plaintiff leadership</div>
      <div class="sub">${l.leadership.count} firm${l.leadership.count === 1 ? "" : "s"} · MDL ${l.mdl}</div>
      <div style="margin-top:8px">Lead counsel: ${leads}</div></a>`;
  }).join("");
  app.innerHTML = `
    <h1>Who's on each side of major mass torts and AI litigation</h1>
    <p class="lede">Business development intelligence for defense firms, built from public federal court records.
      Search a litigation, company or law firm, or start with the examples below.</p>
    <div class="stats">
      <div class="stat"><b>${s.tracked}</b><span>federal MDLs tracked</span></div>
      <div class="stat"><b>${fmt(s.pending)}</b><span>pending cases across them</span></div>
      <div class="stat"><b>${s.mapped + s.defense}</b><span>counsel maps built</span></div>
      <div class="stat"><b>${s.firms}</b><span>law firms indexed</span></div>
    </div>
    ${headlines().length ? `<h3>Key insights</h3><div class="ins">${headlines().map(([t,b,h]) => `<a class="mini" href="${h}"><b>${t}</b><span style="font-size:14px">${b}</span></a>`).join("")}</div>` : ""}
    <h3>Example maps</h3>
    <div class="grid2" style="margin-bottom:30px">${defense}${lead}</div>
    <div class="card">
      <h2>Litigation landscape</h2>
      <p class="sub" style="margin-top:-6px">Ten federal multidistrict litigations (MDLs) across toxic torts, products liability and tech &amp; AI, ranked by pending cases. Click any row for detail.</p>
      <div class="filters">${sectors.map(x => `<button class="${x===sector?'on':''}" onclick="sector='${x}';overview()">${esc(x)}</button>`).join("")}</div>
      <table><thead><tr><th>Litigation</th><th class="hide-sm">Defendants</th><th class="num">Pending cases</th><th>Data</th></tr></thead>
      <tbody>${rows}</tbody></table>
    </div>
    <div class="card"><h3>How a defense firm uses this</h3>
      <ul style="margin:0;padding-left:20px">
        <li>Before pitching a company, see which firms hold its defense work and how concentrated it is.</li>
        <li>See which plaintiff firms are driving a litigation a client has been named in.</li>
        <li>Follow a firm across litigations to see where it competes and who it works alongside.</li>
      </ul></div>`;
}

function mdlView(slug) {
  const l = L[slug]; if (!l) return notFound();
  let lead;
  if (l.leadership) {
    const roles = ROLE_ORDER.filter(r => l.leadership.roles[r]).map(r => `
      <div class="role"><div class="role-name">${ROLE[r]} <span class="sub">${l.leadership.roles[r].length}</span></div>
      <div class="chips">${l.leadership.roles[r].map(firmLink).join("")}</div></div>`).join("");
    lead = `<div class="card"><h3>Plaintiff leadership</h3>
      <p class="sub" style="margin-top:-4px">${l.leadership.from === "court order"
        ? `Court-appointed leadership from the court's order: <a href="${esc(l.leadership.url)}">${esc(l.leadership.case)}</a>`
        : `Court-appointed leadership from the MDL master docket: <i>${esc(l.leadership.case)}</i>`}</p>${roles}</div>`;
  } else {
    lead = `<div class="note"><b>Plaintiff leadership not mapped yet.</b><div class="sub" style="margin-top:6px">To add it: run
      <code>python3 leadership.py map --mdl ${esc(slug)}</code>, copy <code>.cl_cache/lead_${esc(slug)}.json</code> to
      <code>data/results/${esc(slug)}.json</code>, then run <code>python3 build_page.py</code>.</div></div>`;
  }
  const defense = l.defendants.filter(d => C[d.slug] && (C[d.slug].defense || C[d.slug].defense_manual)).map(d => {
    const c = C[d.slug];
    const sub = c.defense ? `${c.defense.firms.length} firms across ${c.defense.cases} cases` : c.defense_manual.firms.map(k => esc(F[k].name)).join(", ");
    return `<a class="mini" href="#/company/${d.slug}"><div class="t">Who defends ${esc(d.name)}</div><div class="sub">${sub}</div></a>`;
  }).join("");
  const dlead = l.defense_leadership ? `<div class="card"><h3>Court-appointed defense leadership${l.defense_leadership.note ? " (" + esc(l.defense_leadership.note) + ")" : ""}</h3>
      <p class="sub" style="margin-top:-4px">From the court's order: <a href="${esc(l.defense_leadership.url)}">${esc(l.defense_leadership.source)}</a></p>
      ${ROLE_ORDER.filter(r => l.defense_leadership.roles[r]).map(r => `<div class="role"><div class="role-name">${r === "lead" ? "Defense co-lead counsel" : ROLE[r]}</div>
      <div class="chips">${l.defense_leadership.roles[r].map(firmLink).join("")}</div></div>`).join("")}</div>` : "";
  app.innerHTML = `
    <div class="crumb"><a href="#/">Landscape</a> / ${esc(l.sector)}</div>
    <h1>${esc(l.name)}</h1>
    <p class="lede">${esc(l.summary)}</p>
    <div class="meta">
      <div><span>MDL number</span>${l.mdl}</div>
      <div><span>Pending cases</span>${fmt(l.pending)}</div>
      <div><span>Leadership firms</span>${l.leadership ? l.leadership.count : "—"}</div>
      <div><span>Court</span>${esc(l.court) || "—"}<div class="sub" style="font-weight:normal">${esc(l.judge)}</div></div>
    </div>
    <div class="card"><h3>Defendants</h3>${l.defendants.map(companyLink).join(" · ")}
      ${defense ? `<div class="grid2" style="margin-top:14px">${defense}</div>` : ""}</div>
    ${dlead}
    ${lead}`;
}

function companyView(slug) {
  const c = C[slug]; if (!c) return notFound();
  let def;
  if (c.defense) {
    const top = c.defense.firms[0].cases;
    const share = Math.round(100 * top / c.defense.cases);
    def = `<div class="card"><h3>Defense counsel</h3>
      <p class="sub" style="margin-top:-4px">${esc(c.defense.note)}</p>
      <p><b>${esc(F[c.defense.firms[0].firm].name)}</b> appeared in ${share}% of the ${c.defense.cases} cases sampled,
        and ${c.defense.firms.length - 1} other firms appeared in one or more.</p>
      <table><thead><tr><th>Firm</th><th class="num">Cases</th><th class="hide-sm"></th></tr></thead><tbody>
      ${c.defense.firms.map(r => `<tr class="row" onclick="location.hash='#/firm/${r.firm}'">
        <td><a href="#/firm/${r.firm}">${esc(F[r.firm].name)}</a></td><td class="num">${r.cases}</td>
        <td class="hide-sm" style="width:45%"><div class="bar" style="width:${Math.max(4, 100*r.cases/top)}%"></div></td></tr>`).join("")}
      </tbody></table></div>`;
  } else if (c.defense_manual) {
    def = `<div class="card"><h3>Defense counsel</h3>
      <p class="sub" style="margin-top:-4px">From court and news records, not the federal case sample, so no case counts:
        <a href="${esc(c.defense_manual.url)}">${esc(c.defense_manual.source)}</a></p>
      <div class="chips">${c.defense_manual.firms.map(firmLink).join("")}</div></div>`;
  } else {
    def = `<div class="note"><b>Defense counsel not mapped yet.</b><div class="sub" style="margin-top:6px">To add it: run
      <code>python3 counsel.py "${esc(c.name)}"</code>, then <code>python3 export_defense.py "${esc(c.name)}"</code> and <code>python3 build_page.py</code>.</div></div>`;
  }
  const mdls = c.mdls.map(s => L[s]).map(l => `<a class="mini" href="#/mdl/${l.slug}"><div class="t">${esc(l.name)}</div>
      <div class="sub">MDL ${l.mdl} · ${fmt(l.pending)} pending</div><div style="margin-top:6px;font-size:14px">${esc(l.summary)}</div></a>`).join("");
  app.innerHTML = `
    <div class="crumb"><a href="#/">Landscape</a> / Company</div>
    <h1>${esc(c.name)}</h1>
    <p class="lede">Defendant in ${c.mdls.length} of the mass torts tracked here.</p>
    ${def}
    ${mdls ? `<h3>Mass torts naming ${esc(c.name)}</h3><div class="grid2">${mdls}</div>` : ""}`;
}

function firmView(key) {
  const f = F[key]; if (!f) return notFound();
  const def = f.defense.map(d => `<tr><td><a href="#/company/${d.company}">${esc(C[d.company].name)}</a></td>
      <td>Defense counsel</td><td class="num">${d.cases == null ? "court/news record" : d.cases + " case" + (d.cases > 1 ? "s" : "")}</td></tr>`).join("")
    + f.defense_leadership.map(x => `<tr><td><a href="#/mdl/${x.mdl}">${esc(L[x.mdl].name)}</a></td>
      <td>Court-appointed defense co-lead${x.note ? " (" + esc(x.note) + ")" : ""}</td><td class="num">MDL ${L[x.mdl].mdl}</td></tr>`).join("");
  const lead = f.leadership.map(x => `<tr><td><a href="#/mdl/${x.mdl}">${esc(L[x.mdl].name)}</a></td>
      <td>${x.roles.map(r => ROLE[r]).join(", ")} (plaintiff)</td><td class="num">MDL ${L[x.mdl].mdl}</td></tr>`).join("");
  const isDef = f.defense.length || f.defense_leadership.length;
  const side = isDef && f.leadership.length ? "Appears on both sides in the data mapped here."
             : isDef ? "Appears as defense counsel in the data mapped here."
             : "Appears in court-appointed plaintiff leadership in the data mapped here.";
  app.innerHTML = `
    <div class="crumb"><a href="#/">Landscape</a> / Law firm</div>
    <h1>${esc(f.name)}</h1>
    <p class="lede">${side}</p>
    <div class="card"><h3>Appearances</h3>
      <table><thead><tr><th>Matter</th><th>Role</th><th class="num"></th></tr></thead><tbody>${def}${lead}</tbody></table></div>`;
}

const TAGS = {"Small sample":"wind","Locked in":"lock","Concentrated":"conc","Open field":"open","Mostly open":"fill","Partly resolved":"mat","Winding down":"wind"};
const tag = t => `<span class="tag ${TAGS[t]||''}">${esc(t)}</span>`;
const waiting = what => `<p class="empty-note">Fills in once ${what} ${what.endsWith("s") ? "are" : "is"} mapped. Run <code>python3 update_all.py</code>.</p>`;

function headlines() {
  const I = DATA.insights, out = [];
  const young = I.lifecycle.filter(x => x.stage === "Mostly open");
  if (young.length) out.push(["Where the work is still ahead",
    `${young.length} of ${I.lifecycle.length} litigations have resolved under 10% of filed cases, led by ${esc(L[young[0].slug].name)} at ${young[0].resolved}%.`, "#/insights"]);
  const solid = I.concentration.filter(x => x.label !== "Small sample");
  if (solid.length) { const o = solid[0];
    out.push([solid.length < 2 ? "Defense concentration" : o.label === "Open field" ? "Most open defense panel" : "Least concentrated defense panel",
      `${esc(C[o.company].name)}'s top firm holds ${o.share}% of sampled cases across ${o.firms} firms (${o.label.toLowerCase()}).`, `#/company/${o.company}`]); }
  if (I.power_players.length) { const p = I.power_players[0];
    out.push(["Plaintiff firm in the most leadership roles", `${esc(F[p.firm].name)} sits in court-appointed leadership in ${p.mdls.length} MDLs.`, `#/firm/${p.firm}`]); }
  if (I.defense_networks.length) { const d = I.defense_networks[0];
    const parts = [d.companies.length ? `${d.companies.length} compan${d.companies.length > 1 ? "ies" : "y"}` : "", d.mdls.length ? `defense leadership in ${d.mdls.length} MDL${d.mdls.length > 1 ? "s" : ""}` : ""].filter(Boolean).join(" plus ");
    out.push(["Broadest defense footprint", `${esc(F[d.firm].name)}: ${parts}.`, `#/firm/${d.firm}`]); }
  if (I.sectors.length) { const tot = I.sectors.reduce((a,b)=>a+b[1],0);
    out.push(["Biggest sector by pending cases", `${esc(I.sectors[0][0])}: ${Math.round(100*I.sectors[0][1]/tot)}% of cases tracked.`, "#/insights"]); }
  return out.slice(0, 3);
}

function insightsView() {
  const I = DATA.insights;
  const tot = I.sectors.reduce((a,b)=>a+b[1],0) || 1;
  const sectors = I.sectors.map(([k,v]) => `<tr><td>${esc(k)}</td><td class="num">${fmt(v)}</td>
    <td style="width:45%"><div class="bar" style="width:${Math.max(2,100*v/I.sectors[0][1])}%"></div></td><td class="num">${Math.round(100*v/tot)}%</td></tr>`).join("");
  const life = I.lifecycle.map(x => `<tr class="row" onclick="location.hash='#/mdl/${x.slug}'"><td><a href="#/mdl/${x.slug}">${esc(L[x.slug].name)}</a></td>
    <td class="num">${x.resolved}%</td><td>${tag(x.stage)}</td><td class="num">${fmt(L[x.slug].pending)}</td></tr>`).join("");
  const conc = I.concentration.map(x => `<tr class="row" onclick="location.hash='#/company/${x.company}'"><td><a href="#/company/${x.company}">${esc(C[x.company].name)}</a></td>
    <td>${esc(F[x.top].name)}</td><td class="num">${x.share}%</td><td class="num">${x.cases}</td><td class="num">${x.firms}</td><td>${tag(x.label)}</td></tr>`).join("");
  const power = I.power_players.map(x => `<tr><td><a href="#/firm/${x.firm}">${esc(F[x.firm].name)}</a></td>
    <td>${x.mdls.map(m => `<a href="#/mdl/${m}">${esc(L[m].name)}</a>`).join(", ")}</td><td class="num">${x.lead}</td></tr>`).join("");
  const nets = I.defense_networks.map(x => `<tr><td><a href="#/firm/${x.firm}">${esc(F[x.firm].name)}</a></td>
    <td>${[...x.companies.map(c => `<a href="#/company/${c}">${esc(C[c].name)}</a>`),
           ...x.mdls.map(m => `<a href="#/mdl/${m}">${esc(L[m].name)}</a> (court-appointed lead)`)].join(", ")}</td></tr>`).join("");
  const both = I.both_sides.map(k => firmLink(k)).join("");
  const watch = DATA.watchlist.map(w => `<tr><td><b>${esc(w.name)}</b><div class="sub">${esc(w.sector)}</div></td><td>${esc(w.where)}</td><td>${esc(w.defendants)}</td><td class="sub">${esc(w.note)}</td></tr>`).join("");
  app.innerHTML = `
    <h1>Insights</h1>
    <p class="lede">Patterns across every litigation and company mapped here, recalculated each time the page is rebuilt.</p>
    <div class="card"><h2>Where the cases are</h2>
      <p class="sub" style="margin-top:-6px">Pending cases by sector, across the ${DATA.litigations.length} MDLs tracked.</p>
      <table><tbody>${sectors}</tbody></table></div>
    <div class="card"><h2>Lifecycle: how much is still unresolved</h2>
      <p class="sub" style="margin-top:-6px">Share of all cases ever filed that have already been resolved, dismissed or sent back. Low means most of the trial, settlement and local-counsel work is still ahead.</p>
      <table><thead><tr><th>Litigation</th><th class="num">Resolved</th><th>Stage</th><th class="num">Pending</th></tr></thead><tbody>${life}</tbody></table></div>
    <div class="card"><h2>Defense concentration: who's locked in, who's open</h2>
      <p class="sub" style="margin-top:-6px">How much of each company's sampled defense work goes to its top firm. An open field means the company spreads work across many firms, so a new firm has a realistic way in. Companies with fewer than 5 cases in the public archive are marked small sample.</p>
      ${conc ? `<table><thead><tr><th>Company</th><th>Top firm</th><th class="num">Top share</th><th class="num">Cases</th><th class="num">Firms</th><th></th></tr></thead><tbody>${conc}</tbody></table>` : waiting("defense counsel")}</div>
    <div class="card"><h2>Defense firms with the broadest client footprint</h2>
      <p class="sub" style="margin-top:-6px">Firms defending more than one company or holding court-appointed defense leadership in more than one litigation mapped here: the incumbents to know.</p>
      ${nets ? `<table><thead><tr><th>Firm</th><th>Companies defended and MDL defense roles</th></tr></thead><tbody>${nets}</tbody></table>` : waiting("two or more companies")}</div>
    <div class="card"><h2>Plaintiff firms that lead across litigations</h2>
      <p class="sub" style="margin-top:-6px">Firms with court-appointed leadership in more than one MDL. These firms set strategy across torts, so their moves are an early signal of where litigation heads next.</p>
      ${power ? `<table><thead><tr><th>Firm</th><th>MDLs</th><th class="num">Lead roles</th></tr></thead><tbody>${power}</tbody></table>` : waiting("leadership maps")}</div>
    ${both ? `<div class="card"><h2>Firms on both sides</h2><p class="sub" style="margin-top:-6px">Firms appearing as defense counsel and in plaintiff leadership. Check these by hand: it can be a real dual practice or a data error.</p><div class="chips">${both}</div></div>` : ""}
    <div class="card"><h2>Watchlist: outside federal court</h2>
      <p class="sub" style="margin-top:-6px">Major litigation running in state court, which the federal-court tools can't map yet.</p>
      <table><thead><tr><th>Litigation</th><th>Where</th><th>Defendants</th><th>Status</th></tr></thead><tbody>${watch}</tbody></table></div>`;
}

function notFound() { app.innerHTML = `<h1>Not found</h1><p><a href="#/">Back to the landscape</a></p>`; }

function route() {
  const [, kind, id] = location.hash.replace(/^#/, "").split("/");
  ({mdl: mdlView, company: companyView, firm: firmView, insights: insightsView}[kind] || overview)(id);
  window.scrollTo(0, 0);
  closeResults();
}

/* search */
const q = document.getElementById("q"), box = document.getElementById("results");
const INDEX = [
  ...DATA.litigations.map(l => ({kind:"Litigation", label:l.name, sub:`MDL ${l.mdl} · ${l.defendants.map(d=>d.name).join(", ")}`,
      text:`${l.name} ${l.summary} ${l.sector} mdl ${l.mdl} ${l.defendants.map(d=>d.name).join(" ")}`, href:`#/mdl/${l.slug}`})),
  ...Object.values(C).map(c => ({kind:"Company", label:c.name, sub:c.defense ? "Defense counsel mapped" : `${c.mdls.length} mass tort${c.mdls.length>1?"s":""}`,
      text:c.name, href:`#/company/${c.slug}`})),
  ...Object.values(F).map(f => ({kind:"Law firm", label:f.name, sub:f.defense.length ? "Defense counsel" : "Plaintiff leadership",
      text:f.name, href:`#/firm/${f.key}`})),
];
let active = -1;
function closeResults() { box.style.display = "none"; active = -1; }
q.addEventListener("input", () => {
  const terms = q.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  if (!terms.length) return closeResults();
  const hits = INDEX.filter(i => terms.every(t => i.text.toLowerCase().includes(t))).slice(0, 12);
  box.innerHTML = hits.length ? hits.map(h => `<a href="${h.href}"><span class="kind">${h.kind}</span>${esc(h.label)}<div class="sub">${esc(h.sub)}</div></a>`).join("")
                              : `<div class="empty">Nothing mapped matches “${esc(q.value)}”.</div>`;
  box.style.display = "block"; active = -1;
});
q.addEventListener("keydown", e => {
  const links = [...box.querySelectorAll("a")];
  if (!links.length) return;
  if (e.key === "ArrowDown") { active = Math.min(active + 1, links.length - 1); e.preventDefault(); }
  else if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); e.preventDefault(); }
  else if (e.key === "Enter") { location.hash = (links[active] || links[0]).getAttribute("href"); q.value = ""; q.blur(); return; }
  else if (e.key === "Escape") { closeResults(); return; }
  links.forEach((a, i) => a.classList.toggle("active", i === active));
});
box.addEventListener("click", () => { q.value = ""; });
document.addEventListener("click", e => { if (!e.target.closest(".search")) closeResults(); });
document.getElementById("asof").textContent = DATA.as_of;
window.addEventListener("hashchange", route);
route();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    data = build_data()
    os.makedirs("docs", exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(TEMPLATE.replace("__DATA__", payload))
    s = data["stats"]
    print(f"Wrote docs/index.html: {s['tracked']} MDLs, {s['mapped']} leadership maps, "
          f"{s['defense']} defense maps, {s['firms']} firms.")
