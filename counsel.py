#!/usr/bin/env python3
"""
counsel.py — which firms represented WHICH SIDE.

    python3 counsel.py "Johnson & Johnson" --dump          # see the raw shape first
    python3 counsel.py "Johnson & Johnson" --since 2015
    python3 counsel.py "Johnson & Johnson" --max-dockets 40

The problem this solves
-----------------------
panel.py returns every firm on a docket with no idea which side it was on.
In the Johnson & Johnson run, Barnes & Thornburg (defense) and Lieff
Cabraser (plaintiff) sit in the same list. Anyone in the field can sort them
by name — which means the user supplies the judgment, and that caps what the
output is worth.

The /parties/ endpoint carries what the search index does not: each party's
TYPE (plaintiff, defendant, third-party) and its OWN attorneys. That turns
"firms on this docket" into "firms that defended this company," which is the
actual panel question.

Cost: one request per docket. 123 dockets is roughly three minutes.

Firm names come from the attorney's contact block, which is free text typed
by a clerk. Extraction is heuristic and will be imperfect — run --dump and
read a few before trusting the aggregate.

Needs a CourtListener token: --token, or export CL_TOKEN.
"""

import argparse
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

SEARCH = "https://www.courtlistener.com/api/rest/v4/search/"
PARTIES = "https://www.courtlistener.com/api/rest/v4/parties/"
ATTORNEYS = "https://www.courtlistener.com/api/rest/v4/attorneys/"
PAUSE = 13.0

SUFFIXES = ("llp", "llc", "pc", "pa", "pllc", "ltd", "lp", "plc", "chartered",
            "co", "inc", "pllp", "aplc", "apc", "lpa", "esqs", "esq",
            "ll", "l", "p", "pl")

# Lines in a contact block that are plainly not a firm name.
NOT_FIRM = re.compile(
    r"^\s*(\d|p\.?\s?o\.?\s+box|suite|ste\.?|floor|fl\.?|email|tel|phone|fax"
    r"|attn|[\w.+-]+@|\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4})", re.I)

STATE_ZIP = re.compile(r",?\s*[A-Z]{2}\s+\d{5}(-\d{4})?\s*$")


ALIAS_FILE = "firm_aliases.json"
_ALIASES = None


def load_aliases(path=ALIAS_FILE):
    """canonical-key -> canonical display name, for every listed variant.

    Normalisation handles spelling. It cannot know that Locke Lord Bissell &
    Liddell became Locke Lord, or that Drinker Biddle is now Faegre Drinker.
    Those are the same client relationship and must count as one firm. Only a
    person can make that call, so it lives in an editable file.
    """
    global _ALIASES
    if _ALIASES is not None:
        return _ALIASES
    _ALIASES = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for canon, variants in data.items():
                if canon.startswith("_"):
                    continue
                for v in [canon] + list(variants):
                    _ALIASES[_base_norm(v)] = canon
        except Exception as e:
            print(f"  ! could not read {path}: {e}", file=sys.stderr)
    return _ALIASES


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
    """Canonical key, with curated aliases applied after normalisation."""
    base = _base_norm(name)
    canon = load_aliases().get(base)
    return _base_norm(canon) if canon else base


def firm_from_contact(contact, attorney_name=""):
    """Pull a firm name out of a free-text contact block.

    Clerks type these by hand. The firm is usually the first line that is not
    the attorney's own name, a street address, or contact details — but not
    always, so this is a best effort and the aggregate needs eyeballing.
    """
    if not contact:
        return None
    an = " ".join(str(attorney_name).lower().split())
    for raw in str(contact).splitlines():
        line = raw.strip().strip(",")
        if not line or len(line) < 4:
            continue
        if NOT_FIRM.match(line):
            continue
        if STATE_ZIP.search(line):
            continue
        low = " ".join(line.lower().split())
        if an and (low == an or low.startswith(an)):
            continue                      # the attorney, not the firm
        if low.endswith(", esq") or low.endswith(" esq"):
            continue
        return line
    return None


CACHE_DIR = ".cl_cache"


def cache_key(url, params):
    import hashlib
    raw = url + "|" + json.dumps(params or {}, sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def cached_get(url, token, params=None, tries=3):
    """Disk-cached GET.

    Docket party and attorney records do not change. Caching them means a
    re-run costs zero requests, which matters when the quota is the binding
    constraint rather than time.
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    fp = os.path.join(CACHE_DIR, cache_key(url, params) + ".json")
    if os.path.exists(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    data = get(url, token, params, tries)
    if data is not None:
        try:
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            pass
    return data


def get(url, token, params=None, tries=3):
    headers = {"User-Agent": "counsel-map/0.1"}
    if token:
        headers["Authorization"] = f"Token {token}"
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=60)
            if r.status_code == 429:
                # Say so. Sleeping silently for 90s looks like a freeze and
                # sent the last debugging session down the wrong path.
                wait = 20 * (i + 1)
                print(f"  ! rate limited by CourtListener — waiting {wait}s "
                      f"(attempt {i + 1}/{tries})", flush=True)
                if i == tries - 1:
                    print("  ! quota is exhausted. Wait for the window to "
                          "reset, or lower --max-dockets.", flush=True)
                    return None
                time.sleep(wait)
                continue
            if r.status_code == 503:
                print(f"  ! CourtListener returned 503 — retrying", flush=True)
                time.sleep(15 * (i + 1))
                continue
            if r.status_code in (401, 403):
                sys.exit(f"\n{r.status_code} — this endpoint needs a token. "
                         f"Get one free at courtlistener.com and pass "
                         f"--token, or export CL_TOKEN.")
            if r.status_code == 404:
                return None
            r.raise_for_status()
            time.sleep(PAUSE)
            return r.json()
        except requests.RequestException as e:
            if i == tries - 1:
                print(f"  ! {type(e).__name__}: {e}", file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))
    return None


def find_dockets(party, token, nos, since, limit):
    """Search for dockets naming this party; return (docket_id, meta)."""
    params = {"q": f'party:("{party}")', "type": "r",
              "order_by": "dateFiled desc"}
    if nos:
        params["nature_of_suit"] = nos
    if since:
        params["filed_after"] = f"01/01/{since}"

    out, seen, url, first = [], set(), SEARCH, True
    while url and len(out) < limit:
        data = get(url, token, params if first else None)
        first = False
        if not data:
            break
        for r in data.get("results") or []:
            did = r.get("docket_id") or r.get("id")
            if not did or did in seen:
                continue
            seen.add(did)
            out.append((did, {"court": r.get("court_id"),
                              "date": (r.get("dateFiled") or "")[:10],
                              "case": r.get("caseName")}))
            if len(out) >= limit:
                break
        url = data.get("next")
    return out


def id_from_uri(uri):
    m = re.search(r"/(\d+)/?$", str(uri or ""))
    return int(m.group(1)) if m else None


def fetch_attorneys(docket_id, token):
    """attorney_id -> {name, contact_raw, party_ids}

    The nested attorney array on a party carries only URLs and IDs — no
    contact block, so no firm name. The /attorneys/ endpoint has the full
    record plus parties_represented, which is what lets a firm be tied to a
    specific party rather than to the docket as a whole.
    """
    out, url, first = {}, ATTORNEYS, True
    params = {"docket": docket_id, "filter_nested_results": "True"}
    while url:
        data = cached_get(url, token, params if first else None)
        first = False
        if not data:
            break
        for at in data.get("results") or []:
            aid = at.get("id")
            if aid is None:
                continue
            pids = set()
            for pr in at.get("parties_represented") or []:
                pid = (pr.get("party_id") if isinstance(pr, dict) else None)
                if pid is None and isinstance(pr, dict):
                    pid = id_from_uri(pr.get("party"))
                if pid is None:
                    pid = id_from_uri(pr)
                if pid is not None:
                    pids.add(pid)
            out[aid] = {"name": at.get("name") or "",
                        "contact": at.get("contact_raw") or "",
                        "parties": pids}
        url = data.get("next")
    return out


def party_type(p):
    pts = p.get("party_types") or []
    for pt in pts:
        n = (pt.get("name") or "").strip()
        if n:
            return n
    return "Unknown"


def side_of(type_name):
    t = (type_name or "").lower()
    if "plaintiff" in t or "petitioner" in t or "relator" in t:
        return "plaintiff"
    if "defendant" in t or "respondent" in t:
        return "defendant"
    if "third party" in t or "third-party" in t:
        return "third-party"
    if "intervenor" in t or "amicus" in t:
        return "other"
    return "unknown"


def main():
    ap = argparse.ArgumentParser(description=__doc__,
            formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("party")
    ap.add_argument("--token", default=os.environ.get("CL_TOKEN"))
    ap.add_argument("--nos", default="365")
    ap.add_argument("--since", type=int, default=2015)
    ap.add_argument("--max-dockets", dest="max_dockets", type=int, default=40,
                    help="two API calls per docket, so 40 is about 2 minutes. "
                         "Raise once you trust the output.")
    ap.add_argument("--dump", action="store_true",
                    help="print one raw party record and stop")
    a = ap.parse_args()
    if not a.token:
        sys.exit("Need a token: --token T, or export CL_TOKEN=T")

    print(f"\nFinding dockets naming: {a.party}")
    dockets = find_dockets(a.party, a.token, a.nos or None, a.since,
                           a.max_dockets)
    if not dockets:
        sys.exit("  No dockets found.")
    cached = len(os.listdir(CACHE_DIR)) if os.path.isdir(CACHE_DIR) else 0
    print(f"  {len(dockets)} dockets, two calls each (~{len(dockets) * 2} "
          f"requests).")
    if cached:
        print(f"  {cached} responses already cached — those cost nothing.")
    print(f"  Ctrl-C is safe; anything fetched stays cached.")

    target = " ".join(a.party.lower().split())
    # firm -> side -> docket count
    by_side = defaultdict(Counter)
    for_target = Counter()
    display = {}
    seen_types = Counter()
    no_attys = 0
    fails = 0

    for i, (did, meta) in enumerate(dockets, 1):
        data = cached_get(PARTIES, a.token, {"docket": did,
                                             "filter_nested_results": "True"})
        if not data:
            fails += 1
            if fails >= 3:
                print(f"\n  Stopping after {fails} failed requests — most "
                      f"likely the rate limit.\n  Results so far are shown "
                      f"below. Re-running is free: responses are cached.")
                break
            continue
        fails = 0
        results = data.get("results") or []
        attys = {} if a.dump else fetch_attorneys(did, a.token)

        if a.dump:
            print(f"\n--- raw party record, docket {did} ---")
            print(json.dumps(results[0] if results else data, indent=2)[:2600])
            print("\nparty_types seen on this docket:")
            for p in results:
                print(f"  {party_type(p):<28} {str(p.get('name'))[:44]}")
            return 0

        # firms are counted once per docket per side
        docket_firms = defaultdict(set)
        target_firms = set()
        for p in results:
            ptype = party_type(p)
            seen_types[ptype] += 1
            side = side_of(ptype)
            is_target = target in " ".join(str(p.get("name", "")).lower().split())
            pid = p.get("id")
            # an attorney belongs to this party either because the party's
            # nested list names them, or because their own
            # parties_represented points back here
            aids = {x.get("attorney_id") for x in (p.get("attorneys") or [])
                    if x.get("attorney_id") is not None}
            aids |= {aid for aid, rec in attys.items() if pid in rec["parties"]}
            if not aids:
                no_attys += 1
            for aid in aids:
                rec = attys.get(aid)
                if not rec:
                    continue
                nm = firm_from_contact(rec["contact"], rec["name"])
                if not nm:
                    continue
                key = norm_firm(nm)
                if not key:
                    continue
                if key not in display or len(nm) > len(display[key]):
                    display[key] = nm
                docket_firms[side].add(key)
                if is_target:
                    target_firms.add(key)

        for side, firms in docket_firms.items():
            for f in firms:
                by_side[side][f] += 1
        for f in target_firms:
            for_target[f] += 1

        if i % 5 == 0 or i == len(dockets):
            resolved = sum(len(v) for v in by_side.values())
            print(f"    {i}/{len(dockets)}  firms resolved so far: {resolved}",
                  flush=True)

    def show(counter, title, n=20):
        if not counter:
            print(f"\n  {title}\n    (none resolved)")
            return
        print(f"\n  {title}")
        top = counter.most_common(n)
        w = max(c for _, c in top)
        for k, c in top:
            bar = "\u2588" * max(1, round(20 * c / w))
            print(f"    {c:>4}  {bar:<20} {display.get(k, k)[:52]}")

    print(f"\n{'=' * 70}")
    show(for_target, f"Firms that represented {a.party} (dockets)", 20)
    show(by_side["defendant"], "All defense-side firms", 20)
    show(by_side["plaintiff"], "All plaintiff-side firms", 15)

    print(f"\n  party types encountered: "
          + ", ".join(f"{t}({c})" for t, c in seen_types.most_common(6)))
    if no_attys:
        print(f"  {no_attys} parties had no attorney record — RECAP does not "
              f"always capture counsel.")
    print(f"\n  The first table is the panel answer. The other two are the "
          f"wider bar\n  appearing in the same matters.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
