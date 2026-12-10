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
    s = re.sub(r"\s*\((?:new orleans|[a-z .]+, [a-z]{2})\)\s*$", "", name.strip(), flags=re.I)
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
            firms[k] = {"key": k, "name": clean_name(name), "defense": [], "leadership": []}
        return firms[k]

    litigations = []
    for slug, m in mdls.items():
        inf = info.get(slug, {})
        entry = {
            "slug": slug, "name": m["name"], "mdl": m["mdl"], "pending": m.get("pending"),
            "sector": inf.get("sector", "Other"), "summary": inf.get("summary", ""),
            "defendants": [{"name": d, "slug": slugify(d)} for d in inf.get("defendants", [])],
            "leadership": None,
        }
        lead = load_json(f"data/results/{slug}.json")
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

    return {
        "litigations": litigations,
        "companies": companies,
        "firms": firms,
        "stats": {
            "tracked": len(litigations),
            "pending": sum(e["pending"] or 0 for e in litigations),
            "mapped": sum(1 for e in litigations if e["leadership"]),
            "defense": sum(1 for c in companies.values() if c["defense"]),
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
  .search { position:relative; flex:1; max-width:520px; margin-left:auto; }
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
  <div class="search">
    <input id="q" type="search" placeholder="Search a litigation, company or law firm…" autocomplete="off">
    <div class="results" id="results"></div>
  </div>
</div></header>
<main id="app"></main>
<footer>
  Data: <a href="https://www.courtlistener.com/">CourtListener</a> (Free Law Project) federal court records and JPML master dockets.
  Pending-action counts from JPML statistics, March 2026. The public archive is incomplete, so counts are a floor, not a census.
  Built with Claude by Berj Chekijian.
</footer>
<script>
const DATA = __DATA__;
const L = Object.fromEntries(DATA.litigations.map(l => [l.slug, l]));
const C = DATA.companies, F = DATA.firms;
const ROLE = {lead:"Lead counsel", liaison:"Liaison counsel", executive:"Executive committee", steering:"Steering committee"};
const ROLE_ORDER = ["lead","liaison","executive","steering"];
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
      <td>${l.leadership ? '<span class="badge">Leadership mapped</span>' : ''}${l.defendants.some(d => C[d.slug] && C[d.slug].defense) ? '<span class="badge gold">Defense mapped</span>' : ''}</td>
    </tr>`).join("");
  const defense = Object.values(C).filter(c => c.defense).map(c => {
    const top = c.defense.firms[0];
    return `<a class="mini" href="#/company/${c.slug}"><div class="t">Who defends ${esc(c.name)}</div>
      <div class="sub">${c.defense.firms.length} firms across ${c.defense.cases} cases</div>
      <div style="margin-top:8px">Top firm: <b>${esc(F[top.firm].name)}</b> (${top.cases} cases)</div></a>`;
  }).join("");
  const lead = DATA.litigations.filter(l => l.leadership).map(l => {
    const leads = (l.leadership.roles.lead || []).slice(0, 3).map(k => esc(F[k].name)).join(", ");
    return `<a class="mini" href="#/mdl/${l.slug}"><div class="t">${esc(l.name)} plaintiff leadership</div>
      <div class="sub">${l.leadership.count} firms · MDL ${l.mdl}</div>
      <div style="margin-top:8px">Lead counsel: ${leads}</div></a>`;
  }).join("");
  app.innerHTML = `
    <h1>Who's on each side of America's biggest mass torts</h1>
    <p class="lede">Business development intelligence for defense firms, built from public federal court records.
      Search a litigation, company or law firm, or start with the examples below.</p>
    <div class="stats">
      <div class="stat"><b>${s.tracked}</b><span>mass-tort MDLs tracked</span></div>
      <div class="stat"><b>${fmt(s.pending)}</b><span>pending cases across them</span></div>
      <div class="stat"><b>${s.mapped + s.defense}</b><span>counsel maps built</span></div>
      <div class="stat"><b>${s.firms}</b><span>law firms indexed</span></div>
    </div>
    <h3>Example maps</h3>
    <div class="grid2" style="margin-bottom:30px">${defense}${lead}</div>
    <div class="card">
      <h2>Mass-tort landscape</h2>
      <p class="sub" style="margin-top:-6px">The largest federal multidistrict litigations (MDLs), ranked by pending cases. Click any row for detail.</p>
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
      <p class="sub" style="margin-top:-4px">Court-appointed leadership from the MDL master docket: <i>${esc(l.leadership.case)}</i></p>${roles}</div>`;
  } else {
    lead = `<div class="note"><b>Plaintiff leadership not mapped yet.</b><div class="sub" style="margin-top:6px">To add it: run
      <code>python3 leadership.py map --mdl ${esc(slug)}</code>, copy <code>.cl_cache/lead_${esc(slug)}.json</code> to
      <code>data/results/${esc(slug)}.json</code>, then run <code>python3 build_page.py</code>.</div></div>`;
  }
  const defense = l.defendants.filter(d => C[d.slug] && C[d.slug].defense).map(d =>
    `<a class="mini" href="#/company/${d.slug}"><div class="t">Who defends ${esc(d.name)}</div>
     <div class="sub">${C[d.slug].defense.firms.length} firms across ${C[d.slug].defense.cases} cases</div></a>`).join("");
  app.innerHTML = `
    <div class="crumb"><a href="#/">Landscape</a> / ${esc(l.sector)}</div>
    <h1>${esc(l.name)}</h1>
    <p class="lede">${esc(l.summary)}</p>
    <div class="meta">
      <div><span>MDL number</span>${l.mdl}</div>
      <div><span>Pending cases (Mar 2026)</span>${fmt(l.pending)}</div>
      <div><span>Leadership firms</span>${l.leadership ? l.leadership.count : "—"}</div>
      <div><span>Docket opened</span>${l.leadership ? esc(l.leadership.opened) : "—"}</div>
    </div>
    <div class="card"><h3>Defendants</h3>${l.defendants.map(companyLink).join(" · ")}
      ${defense ? `<div class="grid2" style="margin-top:14px">${defense}</div>` : ""}</div>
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
      <td>Defense counsel</td><td class="num">${d.cases} case${d.cases>1?"s":""}</td></tr>`).join("");
  const lead = f.leadership.map(x => `<tr><td><a href="#/mdl/${x.mdl}">${esc(L[x.mdl].name)}</a></td>
      <td>${x.roles.map(r => ROLE[r]).join(", ")} (plaintiff)</td><td class="num">MDL ${L[x.mdl].mdl}</td></tr>`).join("");
  const side = f.defense.length && f.leadership.length ? "Appears on both sides in the data mapped here."
             : f.defense.length ? "Appears as defense counsel in the data mapped here."
             : "Appears in court-appointed plaintiff leadership in the data mapped here.";
  app.innerHTML = `
    <div class="crumb"><a href="#/">Landscape</a> / Law firm</div>
    <h1>${esc(f.name)}</h1>
    <p class="lede">${side}</p>
    <div class="card"><h3>Appearances</h3>
      <table><thead><tr><th>Matter</th><th>Role</th><th class="num"></th></tr></thead><tbody>${def}${lead}</tbody></table></div>`;
}

function notFound() { app.innerHTML = `<h1>Not found</h1><p><a href="#/">Back to the landscape</a></p>`; }

function route() {
  const [, kind, id] = location.hash.replace(/^#/, "").split("/");
  ({mdl: mdlView, company: companyView, firm: firmView}[kind] || overview)(id);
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
