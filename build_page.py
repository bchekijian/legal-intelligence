#!/usr/bin/env python3
"""
build_page.py: rebuild docs/index.html from the saved leadership maps.

    python3 build_page.py

Reads every file in data/results/ and writes a static page for GitHub Pages.
Copy new results there first (leadership.py saves them as .cl_cache/lead_<mdl>.json).
"""

import glob
import html
import json
import os
from collections import defaultdict

ROLE_ORDER = ["lead", "liaison", "executive", "steering"]
ROLE_LABEL = {
    "lead": "Lead counsel",
    "liaison": "Liaison counsel",
    "executive": "Executive committee",
    "steering": "Steering committee",
}
FEATURED = "talc"


def load():
    out = {}
    for fp in sorted(glob.glob("data/results/*.json")):
        slug = os.path.splitext(os.path.basename(fp))[0]
        with open(fp, encoding="utf-8") as f:
            out[slug] = json.load(f)
    return out


def by_role(firms):
    groups = defaultdict(list)
    for f in firms.values():
        for r in f["roles"]:
            groups[r].append(f["display"])
    return {r: sorted(groups[r], key=str.lower) for r in ROLE_ORDER if groups[r]}


def esc(s):
    return html.escape(str(s))


def featured_block(d):
    m, dk = d["mdl"], d["docket"]
    rows = ""
    for role, names in by_role(d["firms"]).items():
        chips = "".join(f'<span class="chip">{esc(n)}</span>' for n in names)
        rows += (f'<div class="role"><div class="role-name">{ROLE_LABEL[role]}'
                 f'<span class="count">{len(names)}</span></div>'
                 f'<div class="chips">{chips}</div></div>')
    return f"""
    <section class="featured">
      <div class="eyebrow">Example</div>
      <h2>{esc(m['name'])}</h2>
      <div class="meta">
        <div><span>MDL</span>{esc(m['mdl'])}</div>
        <div><span>Pending actions</span>{m['pending']:,}</div>
        <div><span>Docket opened</span>{esc(dk['date'])}</div>
        <div><span>Firms in leadership</span>{len(d['firms'])}</div>
      </div>
      <p class="case">{esc(dk['case'])}</p>
      {rows}
    </section>"""


def other_cards(data):
    cards = ""
    for slug, d in data.items():
        if slug == FEATURED:
            continue
        m = d["mdl"]
        leads = by_role(d["firms"]).get("lead", [])
        lead_txt = ", ".join(esc(x) for x in leads[:3]) or "—"
        if len(leads) > 3:
            lead_txt += f" +{len(leads) - 3}"
        cards += f"""
        <div class="card">
          <div class="card-title">{esc(m['name'])}</div>
          <div class="card-sub">MDL {esc(m['mdl'])} · {m['pending']:,} pending · {len(d['firms'])} firms</div>
          <div class="card-label">Lead counsel</div>
          <div class="card-body">{lead_txt}</div>
        </div>"""
    return cards


def repeat_firms(data):
    seen = defaultdict(list)
    for d in data.values():
        for key, f in d["firms"].items():
            seen[key].append((f["display"], d["mdl"]["name"]))
    rows = ""
    for key, hits in sorted(seen.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(hits) < 2:
            continue
        mdls = ", ".join(esc(h[1]) for h in hits)
        rows += f"<tr><td>{esc(hits[0][0])}</td><td>{mdls}</td></tr>"
    if not rows:
        return ""
    return f"""
    <section>
      <h3>Firms in leadership across more than one MDL</h3>
      <table><thead><tr><th>Firm</th><th>MDLs</th></tr></thead><tbody>{rows}</tbody></table>
    </section>"""


def page(data):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Litigation Intelligence: Mass-Tort Leadership Map</title>
<style>
  :root {{ --ink:#16202c; --muted:#5b6675; --line:#e3e6ea; --bg:#f7f7f5; --accent:#1f4e79; --chip:#eef2f6; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--ink);
         font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }}
  main {{ max-width:900px; margin:0 auto; padding:48px 24px 64px; }}
  h1 {{ font-family:Georgia,"Times New Roman",serif; font-weight:normal; font-size:34px; margin:0 0 8px; }}
  .lede {{ color:var(--muted); font-size:17px; max-width:680px; margin:0 0 36px; }}
  section {{ margin-bottom:40px; }}
  .featured {{ background:#fff; border:1px solid var(--line); border-radius:10px; padding:28px; }}
  .eyebrow {{ text-transform:uppercase; letter-spacing:.08em; font-size:12px; color:var(--accent); font-weight:600; }}
  h2 {{ font-family:Georgia,serif; font-weight:normal; font-size:26px; margin:4px 0 16px; }}
  h3 {{ font-size:15px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:0 0 14px; }}
  .meta {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:14px; }}
  .meta div {{ font-size:20px; font-weight:600; }}
  .meta span {{ display:block; font-size:12px; font-weight:normal; color:var(--muted); }}
  .case {{ color:var(--muted); font-size:13px; font-style:italic; margin:0 0 22px; }}
  .role {{ padding:14px 0; border-top:1px solid var(--line); }}
  .role-name {{ font-weight:600; margin-bottom:8px; }}
  .count {{ margin-left:8px; font-weight:normal; color:var(--muted); font-size:13px; }}
  .chips {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .chip {{ background:var(--chip); border-radius:4px; padding:3px 9px; font-size:13px; }}
  .grid {{ display:grid; grid-template-columns:repeat(2,1fr); gap:14px; }}
  .card {{ background:#fff; border:1px solid var(--line); border-radius:8px; padding:18px; }}
  .card-title {{ font-weight:600; }}
  .card-sub {{ color:var(--muted); font-size:13px; margin-bottom:10px; }}
  .card-label {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.05em; }}
  .card-body {{ font-size:14px; }}
  table {{ width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); border-radius:8px; overflow:hidden; }}
  th, td {{ text-align:left; padding:10px 14px; border-bottom:1px solid var(--line); font-size:14px; }}
  th {{ font-size:12px; color:var(--muted); text-transform:uppercase; letter-spacing:.05em; }}
  .use li {{ margin-bottom:6px; }}
  footer {{ color:var(--muted); font-size:13px; border-top:1px solid var(--line); padding-top:18px; }}
  footer a {{ color:var(--accent); }}
  @media (max-width:640px) {{ .meta {{ grid-template-columns:repeat(2,1fr); }} .grid {{ grid-template-columns:1fr; }} }}
</style>
</head>
<body>
<main>
  <h1>Litigation Intelligence</h1>
  <p class="lede">Who leads the plaintiff side of major mass torts, pulled from court-appointed leadership
  on federal MDL master dockets. Built for defense-firm business development.</p>

  {featured_block(data[FEATURED]) if FEATURED in data else ""}

  <section>
    <h3>Other MDLs mapped</h3>
    <div class="grid">{other_cards(data)}</div>
  </section>

  <section class="use">
    <h3>How a defense firm uses this</h3>
    <ul>
      <li>See which plaintiff firms are driving a litigation a client has been named in.</li>
      <li>Track which plaintiff firms keep taking leadership roles together across torts.</li>
      <li>Pair with the defense-side tools in the repo to see which firms hold a company's defense work.</li>
    </ul>
  </section>

  <footer>
    Data: <a href="https://www.courtlistener.com/">CourtListener</a> (Free Law Project), JPML master dockets.
    Pending-action counts from JPML statistics, March 2026. Coverage of the public archive is incomplete,
    so treat these as a floor, not a census.
  </footer>
</main>
</body>
</html>
"""


if __name__ == "__main__":
    data = load()
    os.makedirs("docs", exist_ok=True)
    with open("docs/index.html", "w", encoding="utf-8") as f:
        f.write(page(data))
    print(f"Wrote docs/index.html from {len(data)} MDLs.")
