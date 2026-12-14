#!/usr/bin/env python3
"""
leadership.py — who runs the plaintiff side of every mass tort.

    python3 leadership.py budget                 # free to call, costs no quota
    python3 leadership.py map --mdl talc         # one MDL
    python3 leadership.py map --all              # every MDL in mdls.json
    python3 leadership.py firms                  # ranked across everything mapped
    python3 leadership.py predict                # does leadership predict size?
    python3 leadership.py firm "Beasley Allen"   # one firm's footprint

Why this and not the defense side
---------------------------------
An earlier attempt tried to pull the DEFENCE bar from MDL master dockets. It
failed for a structural reason worth recording: the master docket organises
the litigation, it does not hold the defendants. Talc's master docket lists a
Plaintiffs' Steering Committee, Lead Counsel and Liaison Counsel in detail,
and almost nothing under "Liaison Counsel for Defendant(s)". The defendants
and their counsel live in the 67,000 member cases.

So the master docket is the wrong place to look for defence counsel and
exactly the right place to look for plaintiff leadership. Leadership
appointments are competitive, judge-approved, public, and concentrated in
about twenty firms that recur across torts.

What a defence firm gets
------------------------
  * Who is actually driving a tort your client has been named in.
  * Where the plaintiff bar is investing — a firm taking leadership is
    committing capital.
  * A concentration signal: when the same heavyweight firms all take
    positions in one MDL, that tort tends to be large.

The last point is testable, which is the reason `predict` exists. JPML
publishes pending counts (talc 67,115; hernia mesh 23,695; AFFF 15,220).
If leadership composition correlates with eventual size, that is a real
indicator available at MDL formation.

Guardrails learned the hard way
-------------------------------
  * Every docket is VERIFIED against a required keyword before use. The
    previous version took the first search hit and mapped Roundup to a
    Facebook privacy case.
  * Requests are paced at one per 13s (free tier is 5/min, 50/hr, 125/day),
    counted against a budget, and cached so re-runs are free.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

try:
    import requests
except ImportError:
    sys.exit("Missing dependency. Run: pip3 install requests")

BASE = "https://www.courtlistener.com/api/rest/v4"
SEARCH, PARTIES, ATTORNEYS = f"{BASE}/search/", f"{BASE}/parties/", f"{BASE}/attorneys/"
USAGE = f"{BASE}/api-usage/"
CACHE_DIR = ".cl_cache"
ALIAS_FILE = "firm_aliases.json"

PACE = 13.0            # free tier is 5/min; 13s leaves headroom
DAILY_BUDGET = 110     # of 125, leaving room for mistakes

SUFFIXES = ("llp", "llc", "pc", "pa", "pllc", "ltd", "lp", "plc", "chartered",
            "co", "inc", "pllp", "aplc", "apc", "lpa", "esqs", "esq",
            "ll", "l", "p", "pl")
NOT_FIRM = re.compile(
    r"^\s*(\d|p\.?\s?o\.?\s+box|suite|ste\.?|floor|fl\.?|email|tel|phone|fax"
    r"|attn|[\w.+-]+@|\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4})", re.I)
STATE_ZIP = re.compile(r",?\s*[A-Z]{2}\s+\d{5}(-\d{4})?\s*$")

# Party-type labels that denote a court-appointed leadership position.
LEADERSHIP = [
    ("lead",       re.compile(r"lead\s+(class\s+)?counsel|lead\s+attorney", re.I)),
    ("liaison",    re.compile(r"liaison", re.I)),
    ("executive",  re.compile(r"executive\s+committee", re.I)),
    ("steering",   re.compile(r"steering\s+committee", re.I)),
    ("co_lead",    re.compile(r"co-?lead", re.I)),
]
ROLE_WEIGHT = {"lead": 4, "co_lead": 3, "executive": 2, "liaison": 2,
               "steering": 1}

_spent, _last, _aliases = 0, 0.0, None


# ------------------------------------------------------------------ names

def _base_norm(name):
    n = str(name).lower().replace("&", " and ").replace(".", "")
    n = " ".join(n.replace(",", " ").split())
    w = n.split()
    if w and w[0] == "the":
        w.pop(0)
    while w and w[-1] in SUFFIXES:
        w.pop()
    return " ".join(w) if w else n


def norm_firm(name):
    global _aliases
    if _aliases is None:
        _aliases = {}
        if os.path.exists(ALIAS_FILE):
            try:
                with open(ALIAS_FILE, encoding="utf-8") as f:
                    for canon, variants in json.load(f).items():
                        if canon.startswith("_"):
                            continue
                        for v in [canon] + list(variants):
                            _aliases[_base_norm(v)] = canon
            except Exception as e:
                print(f"  ! {ALIAS_FILE}: {e}", file=sys.stderr)
    b = _base_norm(name)
    return _base_norm(_aliases[b]) if b in _aliases else b


def firm_from_contact(contact, attorney_name=""):
    if not contact:
        return None
    an = " ".join(str(attorney_name).lower().split())
    for raw in str(contact).splitlines():
        line = raw.strip().strip(",")
        if not line or len(line) < 4 or NOT_FIRM.match(line):
            continue
        if STATE_ZIP.search(line):
            continue
        if an and " ".join(line.lower().split()).startswith(an):
            continue
        return line
    return None


def role_of(label):
    for name, rx in LEADERSHIP:
        if rx.search(label or ""):
            return name
    return None


# ------------------------------------------------------------------- http

def _pace():
    global _last
    w = PACE - (time.time() - _last)
    if w > 0:
        time.sleep(w)
    _last = time.time()


def get(url, token, params=None, use_cache=True, count=True):
    global _spent
    os.makedirs(CACHE_DIR, exist_ok=True)
    key = hashlib.sha1((url + "|" + json.dumps(params or {}, sort_keys=True))
                       .encode()).hexdigest()[:20]
    fp = os.path.join(CACHE_DIR, key + ".json")
    if use_cache and os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    if count and _spent >= DAILY_BUDGET:
        print(f"\n  Budget of {DAILY_BUDGET} requests reached. Everything "
              f"fetched is cached, so re-running later resumes for free.")
        return None
    _pace()
    headers = {"User-Agent": "leadership-map/0.1"}
    if token:
        headers["Authorization"] = f"Token {token}"
    try:
        r = requests.get(url, params=params, headers=headers, timeout=60)
        if count:
            _spent += 1
        if r.status_code == 429:
            print("  ! rate limited despite pacing — pausing 70s", flush=True)
            time.sleep(70)
            return None
        if r.status_code in (401, 403):
            sys.exit(f"  {r.status_code}: token rejected.")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        data = r.json()
        try:
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            pass
        return data
    except requests.RequestException as e:
        print(f"  ! {type(e).__name__}: {e}", file=sys.stderr)
        return None


def id_from_uri(u):
    m = re.search(r"/(\d+)/?$", str(u or ""))
    return int(m.group(1)) if m else None


# ------------------------------------------------------------------- core

def find_master(slug, mdl, token):
    """Locate the JPML master docket, and VERIFY it before returning it.

    The previous version took the first search hit on a loose case-name
    query and silently mapped Roundup to a Facebook biometric privacy case.
    Here the docket number must contain the MDL number and the case name
    must contain a required keyword, or the result is rejected.
    """
    num = str(mdl["mdl"])
    need = mdl["must_match"].lower()
    tried = []
    for q in (f'docket_number:"{num}"', f'"MDL No. {num}"', f'"MDL {num}"'):
        data = get(SEARCH, token, {"q": q, "type": "r"})
        if not data:
            continue
        for r in data.get("results") or []:
            case = (r.get("caseName") or "")
            dn = str(r.get("docketNumber") or "")
            tried.append(f"{dn} {case[:44]}")
            if num not in dn and num not in case:
                continue
            if need not in case.lower():
                continue
            return {"id": r.get("docket_id") or r.get("id"), "case": case,
                    "court": r.get("court_id"), "docket_number": dn,
                    "date": (r.get("dateFiled") or "")[:10]}
    if tried:
        print(f"    rejected {len(tried)} candidate(s); none matched "
              f"MDL {num} + '{need}'")
        for t in tried[:3]:
            print(f"      {t}")
    return None


def leadership_firms(docket_id, token):
    """{firm_key: {display, roles}} for court-appointed plaintiff leadership."""
    parties = get(PARTIES, token, {"docket": docket_id,
                                   "filter_nested_results": "True"})
    if not parties:
        return {}
    attys = {}
    data = get(ATTORNEYS, token, {"docket": docket_id,
                                  "filter_nested_results": "True"})
    for at in (data or {}).get("results") or []:
        pids = set()
        for pr in at.get("parties_represented") or []:
            pid = pr.get("party_id") if isinstance(pr, dict) else None
            pid = pid or id_from_uri(pr.get("party") if isinstance(pr, dict) else pr)
            if pid:
                pids.add(pid)
        attys[at.get("id")] = {"name": at.get("name") or "",
                               "contact": at.get("contact_raw") or "",
                               "parties": pids}

    out = {}
    for p in parties.get("results") or []:
        labels = [t.get("name", "") for t in (p.get("party_types") or [])]
        labels.append(str(p.get("name") or ""))
        roles = {r for r in (role_of(x) for x in labels) if r}
        if not roles:
            continue
        pid = p.get("id")
        aids = {x.get("attorney_id") for x in (p.get("attorneys") or [])}
        aids |= {a for a, rec in attys.items() if pid in rec["parties"]}
        for aid in aids:
            rec = attys.get(aid)
            if not rec:
                continue
            nm = firm_from_contact(rec["contact"], rec["name"])
            if not nm:
                continue
            k = norm_firm(nm)
            e = out.setdefault(k, {"display": nm, "roles": set()})
            if len(nm) > len(e["display"]):
                e["display"] = nm
            e["roles"] |= roles
    return out


def load_mdls():
    if not os.path.exists("mdls.json"):
        sys.exit("mdls.json not found.")
    with open("mdls.json", encoding="utf-8") as f:
        return {k: v for k, v in json.load(f).items() if not k.startswith("_")}


def store(slug):
    return os.path.join(CACHE_DIR, f"lead_{slug}.json")


def load_maps():
    out = {}
    if os.path.isdir(CACHE_DIR):
        for fn in os.listdir(CACHE_DIR):
            if fn.startswith("lead_") and fn.endswith(".json"):
                with open(os.path.join(CACHE_DIR, fn), encoding="utf-8") as f:
                    out[fn[5:-5]] = json.load(f)
    return out


# --------------------------------------------------------------- commands

def cmd_budget(a):
    d = get(USAGE, a.token, count=False, use_cache=False)
    if not d:
        print("  Could not read usage.")
        return 1
    print(json.dumps(d, indent=2)[:1400])
    return 0


def cmd_map(a):
    mdls = load_mdls()
    todo = mdls if a.all else {k: v for k, v in mdls.items() if k == a.mdl}
    if not todo:
        sys.exit(f"Unknown MDL. Known: {', '.join(sorted(mdls))}")
    print(f"\nMapping {len(todo)} MDL(s) at {PACE:.0f}s/request.")
    print(f"Every docket is verified before use. Ctrl-C is safe.\n")

    for slug, mdl in todo.items():
        if os.path.exists(store(slug)) and not a.refresh:
            print(f"  {slug}: cached (--refresh to redo)")
            continue
        print(f"  {slug} (MDL {mdl['mdl']}):")
        d = find_master(slug, mdl, a.token)
        if not d or not d.get("id"):
            print(f"    no verified docket found")
            continue
        print(f"    VERIFIED {d['docket_number']} — {d['case'][:56]}")
        firms = leadership_firms(d["id"], a.token)
        if not firms:
            print(f"    no leadership firms resolved")
            continue
        rec = {"mdl": mdl, "docket": d,
               "firms": {k: {"display": v["display"],
                             "roles": sorted(v["roles"])}
                         for k, v in firms.items()}}
        with open(store(slug), "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
        print(f"    {len(firms)} leadership firms")
        if _spent >= DAILY_BUDGET:
            break
    print(f"\n  {_spent} requests used.")
    return 0


def cmd_firms(a):
    maps = load_maps()
    if not maps:
        sys.exit("Nothing mapped. Run `map --all` first.")
    appear, weight, disp, roles = Counter(), Counter(), {}, defaultdict(Counter)
    for slug, rec in maps.items():
        for k, v in rec["firms"].items():
            appear[k] += 1
            disp[k] = v["display"]
            for r in v["roles"]:
                weight[k] += ROLE_WEIGHT.get(r, 1)
                roles[k][r] += 1
    print(f"\nPlaintiff leadership across {len(maps)} mass torts: "
          f"{', '.join(sorted(maps))}\n")
    print(f"  {'firm':<44}{'torts':>6}{'weight':>8}  roles")
    print("  " + "-" * 82)
    for k, c in sorted(appear.items(), key=lambda kv: (-weight[kv[0]], -kv[1]))[:30]:
        rs = ",".join(f"{r}x{n}" for r, n in roles[k].most_common(3))
        print(f"  {disp[k][:43]:<44}{c:>6}{weight[k]:>8}  {rs}")
    print(f"\n  Weight scores the position, not just the appearance: "
          f"lead {ROLE_WEIGHT['lead']}, "
          f"co-lead {ROLE_WEIGHT['co_lead']},\n  executive/liaison "
          f"{ROLE_WEIGHT['executive']}, steering {ROLE_WEIGHT['steering']}.\n")
    return 0


def cmd_predict(a):
    """Does leadership composition at formation predict eventual size?"""
    maps = load_maps()
    if len(maps) < 4:
        sys.exit(f"Only {len(maps)} mapped. Need at least 4 to compare.")

    # A "repeat player" needs to appear in enough torts to mean something,
    # but 3 is too strict when only a handful are mapped. Scale it.
    appear = Counter()
    for rec in maps.values():
        for k in rec["firms"]:
            appear[k] += 1
    thresh = 3 if len(maps) >= 8 else 2
    repeat = {k for k, c in appear.items() if c >= thresh}

    rows = []
    for slug, rec in maps.items():
        firms = rec["firms"]
        n_rep = sum(1 for k in firms if k in repeat)
        wt = sum(ROLE_WEIGHT.get(r, 1) for v in firms.values()
                 for r in v["roles"])
        rows.append({"slug": slug, "pending": rec["mdl"].get("pending", 0),
                     "firms": len(firms), "repeat": n_rep, "weight": wt})
    rows.sort(key=lambda r: -r["pending"])

    print(f"\nDoes leadership composition track eventual size?")
    print(f"  {len(repeat)} firms hold leadership in {thresh}+ of "
          f"{len(maps)} mapped torts\n")
    print(f"  {'MDL':<14}{'pending':>9}{'firms':>7}{'repeat':>8}{'weight':>8}")
    print("  " + "-" * 48)
    for r in rows:
        print(f"  {r['slug']:<14}{r['pending']:>9,}{r['firms']:>7}"
              f"{r['repeat']:>8}{r['weight']:>8}")

    def spearman(xs, ys):
        """Spearman with tie-aware ranks, and None for a constant column.

        A column of identical values has no rank order. Ranking it anyway
        produces a confident-looking number from nothing — this returned
        rho = -1.00 on an all-zero column before the guard was added.
        """
        n = len(xs)
        if n < 3:
            return None
        if len(set(ys)) < 2 or len(set(xs)) < 2:
            return None                      # constant: undefined, not 1.0

        def rank(v):
            order = sorted(range(len(v)), key=lambda i: v[i])
            out = [0.0] * len(v)
            i = 0
            while i < len(order):            # average ranks within ties
                j = i
                while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                    j += 1
                avg = (i + j) / 2 + 1
                for k in range(i, j + 1):
                    out[order[k]] = avg
                i = j + 1
            return out

        rx, ry = rank(xs), rank(ys)
        mx, my = sum(rx) / n, sum(ry) / n
        num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
        dx = sum((r - mx) ** 2 for r in rx) ** 0.5
        dy = sum((r - my) ** 2 for r in ry) ** 0.5
        return num / (dx * dy) if dx and dy else None

    p = [r["pending"] for r in rows]
    for label, key in (("firm count", "firms"), ("repeat players", "repeat"),
                       ("role weight", "weight")):
        col = [r[key] for r in rows]
        rho = spearman(p, col)
        if rho is None:
            why = ("every value identical — no information"
                   if len(set(col)) < 2 else "too few points")
            print(f"\n  pending vs {label:<16} undefined   ({why})")
            continue
        verdict = ("strong" if abs(rho) > .7 else
                   "moderate" if abs(rho) > .4 else "weak/none")
        print(f"\n  pending vs {label:<16} rho = {rho:+.2f}   {verdict}")

    print(f"\n  n={len(rows)}. Spearman on this few points is suggestive at "
          f"best — a rho\n  above 0.7 is worth pursuing, anything under 0.4 "
          f"means leadership size\n  carries no information about eventual "
          f"scale.\n")
    return 0


def cmd_firm(a):
    maps = load_maps()
    if not maps:
        sys.exit("Nothing mapped yet.")
    key = norm_firm(a.name)
    hits = {s: r for s, r in maps.items() if key in r["firms"]}
    if not hits:
        sys.exit(f"'{a.name}' holds no leadership in {len(maps)} mapped torts.")
    print(f"\n{a.name} — leadership footprint\n")
    for slug, rec in sorted(hits.items(),
                            key=lambda kv: -kv[1]["mdl"].get("pending", 0)):
        v = rec["firms"][key]
        print(f"  {slug:<14} {rec['mdl'].get('pending', 0):>8,} pending   "
              f"{', '.join(v['roles'])}")
    co = Counter()
    disp = {}
    for rec in hits.values():
        for k, v in rec["firms"].items():
            if k != key:
                co[k] += 1
                disp[k] = v["display"]
    print(f"\n  Most frequent co-leadership firms")
    for k, c in co.most_common(12):
        print(f"    {c:>3}  {disp[k][:56]}")
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__,
            formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--token", default=os.environ.get("CL_TOKEN"))
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("budget")
    pm = sub.add_parser("map")
    pm.add_argument("--mdl")
    pm.add_argument("--all", action="store_true")
    pm.add_argument("--refresh", action="store_true")
    sub.add_parser("firms")
    sub.add_parser("predict")
    pf = sub.add_parser("firm"); pf.add_argument("name")
    a = p.parse_args()
    if not a.token:
        sys.exit("Need a token: --token T, or export CL_TOKEN=T")
    return {"budget": cmd_budget, "map": cmd_map, "firms": cmd_firms,
            "predict": cmd_predict, "firm": cmd_firm}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
