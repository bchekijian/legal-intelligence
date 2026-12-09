#!/usr/bin/env python3
"""
panel.py — who defends whom, where, and alongside which co-counsel.

    python3 panel.py probe --token T                      # DO THIS FIRST
    python3 panel.py firm "Nelson Mullins" --token T
    python3 panel.py party "Johnson & Johnson" --token T
    python3 panel.py market --nos 365 --since 2020 --token T
    python3 panel.py cocounsel "Nelson Mullins" --token T

What this is
------------
The most valuable business-development fact in insurance defense is which
firms get which carrier and corporate work. It exists today as tribal
knowledge. It is also sitting in federal appearance records.

CourtListener's search API publishes party, attorney and firm arrays on
every RECAP docket, and firm:(), party:() and attorney:() are fielded
queries — so "every case where this firm appeared" is one request rather
than a crawl.

Nothing here predicts anything. It is entirely retrospective: it maps
relationships that already exist in the public record.

Coverage warning, read it
-------------------------
RECAP is a crowdsourced PACER archive, not a complete one. Independent
sampling of 60 live civil dockets found parties on 60, attorneys on 58 and
firms on 53 — good at the docket level, but coverage across districts and
years is uneven, and skews toward prominent cases. Absence of a firm from
these results is NOT evidence it was absent from the litigation. Treat the
output as a floor and a shape, never as a census.

A free token is required — the dockets, parties and attorneys endpoints
return 401 without one. Rotate any token you have pasted anywhere.
"""

import argparse
import json
import os
import sys
import time
from collections import Counter, defaultdict

try:
    import requests
except ImportError:
    sys.exit("Missing dependency. Run: pip3 install requests")

API = "https://www.courtlistener.com/api/rest/v4/search/"
PAUSE = 1.2
RETRIES = 3

# Where firm/party names live in the search result. Verified names unknown
# until `probe` runs — these are candidates, first match wins.
PARTY_KEYS = ["party", "parties", "party_id"]
FIRM_KEYS = ["firm", "firms", "firm_id"]
ATTY_KEYS = ["attorney", "attorneys", "attorney_id"]

# Common suffixes stripped so "Nelson Mullins LLP" and "Nelson Mullins, LLP"
# are one firm.
SUFFIXES = ("llp", "llc", "pc", "pa", "pllc", "ltd", "lp", "plc",
            "chartered", "co", "inc", "pllp", "aplc", "apc", "lpa",
            "esqs", "esq", "attorneys", "attorney", "at", "law",
            # PACER truncates names mid-suffix: "Barnes and Thornburg Ll"
            "ll", "l", "p", "pl")


def norm_firm(name):
    """Collapse the ways one firm writes its own name.

    Periods are removed BEFORE suffix stripping, so "L.L.P." and "LLP" are
    the same token. Without that, "Shook, Hardy & Bacon L.L.P." and "Shook
    Hardy and Bacon LLP" stay two firms and every count is wrong.
    """
    n = str(name).lower().replace("&", " and ").replace(".", "")
    n = " ".join(n.replace(",", " ").split())
    words = n.split()
    # "The Miller Firm LLC" and "Miller Firm LLC" are one firm
    if words and words[0] == "the":
        words.pop(0)
    while words and words[-1] in SUFFIXES:
        words.pop()
    # never strip a name down to nothing
    return " ".join(words) if words else n


def get(params, token, tries=RETRIES):
    headers = {"User-Agent": "panel-map/0.1"}
    if token:
        headers["Authorization"] = f"Token {token}"
    for i in range(tries):
        try:
            r = requests.get(API, params=params, headers=headers, timeout=60)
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
                sys.exit(f"\n{r.status_code} from CourtListener. This tool "
                         f"needs a free token:\n"
                         f"  https://www.courtlistener.com/help/api/rest/\n"
                         f"Pass it with --token, or set CL_TOKEN in your "
                         f"environment.")
            r.raise_for_status()
            time.sleep(PAUSE)
            return r.json()
        except requests.RequestException as e:
            if i == tries - 1:
                print(f"  ! {type(e).__name__}: {e}", file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))
    return None


def get_url(url, token, tries=RETRIES):
    """Fetch a fully-formed next-page URL (cursor pagination)."""
    headers = {"User-Agent": "panel-map/0.1"}
    if token:
        headers["Authorization"] = f"Token {token}"
    for i in range(tries):
        try:
            r = requests.get(url, headers=headers, timeout=60)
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
            r.raise_for_status()
            time.sleep(PAUSE)
            return r.json()
        except requests.RequestException as e:
            if i == tries - 1:
                print(f"  ! {type(e).__name__}: {e}", file=sys.stderr)
                return None
            time.sleep(5 * (i + 1))
    return None


def pull(q, token, nos=None, since=None, until=None, max_pages=6, quiet=False):
    """Run a fielded query and return all result records.

    v4 uses CURSOR pagination: the `next` field is a complete URL carrying an
    opaque cursor. Incrementing a `page` parameter silently returns page one
    every time — which is exactly what happened, 80 duplicate rows deep,
    before the dedupe made it visible. Always follow `next`.
    """
    params = {"q": q, "type": "r", "order_by": "dateFiled desc"}
    if nos:
        params["nature_of_suit"] = nos
    if since:
        params["filed_after"] = f"01/01/{since}"
    if until:
        params["filed_before"] = f"12/31/{until}"

    out, seen, dupes, page = [], set(), 0, 1
    data = get(params, token)
    if data is None:
        return out, 0
    total = data.get("count") or 0
    while data and page <= max_pages:
        res = data.get("results") or []
        new = 0
        for r in res:
            key = (r.get("docket_id") or r.get("id")
                   or (r.get("court_id"), r.get("docketNumber"))
                   or r.get("absolute_url"))
            if key in seen:
                dupes += 1
                continue
            seen.add(key)
            out.append(r)
            new += 1
        if not quiet:
            print(f"    page {page}: {new} new"
                  + (f" ({len(res) - new} dupes)" if new < len(res) else "")
                  + f"  [{len(out)} of {total}]")
        nxt = data.get("next")
        if not nxt or not res:
            break
        if new == 0:
            # the cursor is not advancing; stop rather than loop on page one
            if not quiet:
                print("    pagination stalled — stopping")
            break
        page += 1
        data = get_url(nxt, token)
    if dupes and not quiet:
        print(f"    {dupes} duplicate rows discarded")
    if not quiet and len(out) < total and page > max_pages:
        print(f"    stopped at --max-pages; {total - len(out)} dockets "
              f"not retrieved")
    return out, total


def field(rec, keys):
    """Pull a list-ish field under whichever key name is present."""
    for k in keys:
        v = rec.get(k)
        if v:
            return v if isinstance(v, list) else [v]
    return []


def uniq_firms(rec):
    """Distinct firms on one docket, canonical name -> best display name.

    A search result repeats each firm once per party, so counting the raw
    array counts a firm six times on a six-party docket. Everything here is
    per DOCKET, which is the unit anyone actually means.

    Names are canonicalised at count time, not just for filtering — without
    it "Barnes & Thornburg LLP" and "Barnes and Thornburg LLP" are two rows
    and the ranking is wrong.
    """
    out = {}
    for f in field(rec, FIRM_KEYS):
        name = str(f).strip()
        key = norm_firm(name)
        if not key:
            continue
        # keep the longest spelling seen as the display form
        if key not in out or len(name) > len(out[key]):
            out[key] = name
    return out


def uniq_parties(rec):
    out = {}
    for pty in field(rec, PARTY_KEYS):
        name = str(pty).strip()
        k = " ".join(name.lower().replace(",", " ").split())
        if k and (k not in out or len(name) > len(out[k])):
            out[k] = name
    return out


def tally(recs, getter):
    """Count distinct dockets per entity, keeping a display name."""
    counts, display = Counter(), {}
    for r in recs:
        for key, name in getter(r).items():
            counts[key] += 1
            if key not in display or len(name) > len(display[key]):
                display[key] = name
    return Counter({display[k]: c for k, c in counts.items()})


# --------------------------------------------------------------- commands

def cmd_why(a):
    """Why are all the counts multiples of the same number?

    Prints the identifying fields and the firm array for a few raw results,
    so the repetition structure is visible rather than inferred.
    """
    recs, total = pull(f'party:("{a.name}")' if a.name else '"products liability"',
                       a.token, nos=a.nos, since=a.since, max_pages=2,
                       quiet=True)
    if not recs:
        print("No results.")
        return 1
    print(f"\n{len(recs)} results after dedupe, {total} reported total\n")
    idk = ["docket_id", "id", "docketNumber", "caseName", "court_id",
           "dateFiled", "absolute_url"]
    for i, r in enumerate(recs[:4]):
        print(f"--- result {i} ---")
        for k in idk:
            if k in r:
                print(f"  {k:<16} {str(r[k])[:70]}")
        fl = field(r, FIRM_KEYS)
        pl = field(r, PARTY_KEYS)
        print(f"  firm array       n={len(fl)}  {json.dumps(fl)[:140]}")
        print(f"  party array      n={len(pl)}  {json.dumps(pl)[:140]}")
        print(f"  distinct firms   n={len(uniq_firms(r))}")
        if "recap_documents" in r:
            print(f"  recap_documents  n={len(r['recap_documents'])}")
        print()
    keys = sorted({k for r in recs[:4] for k in r})
    print("all keys on a result:", ", ".join(keys))
    return 0


def cmd_probe(a):
    """Dump the real shape of one result. Run before trusting anything else."""
    print("Querying one recent product-liability docket...\n")
    recs, total = pull('"products liability"', a.token, nos="365",
                       max_pages=1, quiet=True)
    if not recs:
        print("No results. Check the token and try --nos ''.")
        return 1
    r = recs[0]
    print(f"{total} total hits. Top-level fields on a result:\n")
    for k, v in sorted(r.items()):
        kind = type(v).__name__
        prev = json.dumps(v)[:88] if not isinstance(v, str) else v[:88]
        print(f"  {k:<26} {kind:<8} {prev}")

    print("\nField mapping currently in use:")
    for name, keys in (("party", PARTY_KEYS), ("firm", FIRM_KEYS),
                       ("attorney", ATTY_KEYS)):
        got = next((k for k in keys if k in r), None)
        print(f"  {name:<10} -> {got or 'NOT FOUND — fix the *_KEYS list'}")

    print("\nFull first record:")
    print(json.dumps(r, indent=2)[:2200])
    return 0


def cmd_firm(a):
    """What does this firm appear in, and for whom?"""
    print(f"\nAppearances for: {a.name}")
    recs, total = pull(f'firm:("{a.name}")', a.token, nos=a.nos,
                       since=a.since, max_pages=a.max_pages)
    if not recs:
        print("  Nothing found. Try a shorter form of the name.")
        return 1

    target = norm_firm(a.name)
    courts, years = Counter(), Counter()
    for r in recs:
        courts[r.get("court_id") or r.get("court") or "?"] += 1
        d = (r.get("dateFiled") or "")[:4]
        if d:
            years[d] += 1
    parties = tally(recs, uniq_parties)
    cocounsel = tally(recs, lambda r: {k: v for k, v in uniq_firms(r).items()
                                       if k != target})

    print(f"\n  {len(recs)} dockets sampled of {total} total")
    show(years, "By year", 14)
    show(courts, "By court", 12)
    show(parties, "Parties on those dockets (clients AND opponents)", 18)
    show(cocounsel, "Firms appearing alongside", 15)
    print("\n  Note: the party list mixes the firm's own clients with the "
          "other side.\n  Deciding which is which needs the docket, or a "
          "human who knows the case.")
    return 0


def cmd_party(a):
    """Who represents this company, and where?"""
    print(f"\nCounsel appearing in matters involving: {a.name}")
    recs, total = pull(f'party:("{a.name}")', a.token, nos=a.nos,
                       since=a.since, max_pages=a.max_pages)
    if not recs:
        print("  Nothing found.")
        return 1

    courts, years = Counter(), Counter()
    for r in recs:
        courts[r.get("court_id") or "?"] += 1
        d = (r.get("dateFiled") or "")[:4]
        if d:
            years[d] += 1
    firms = tally(recs, uniq_firms)

    print(f"\n  {len(recs)} dockets sampled of {total} total")
    show(years, "By year", 14)
    show(courts, "By court", 12)
    show(firms, "Firms of record", 25)
    print("\n  This is the panel question. Firms recurring across many of "
          "this party's\n  matters are most likely its panel counsel.")
    return 0


def cmd_market(a):
    """Which firms dominate a practice area, by appearance count."""
    q = a.query or '"products liability"'
    print(f"\nMarket scan: {q}"
          + (f"  nos={a.nos}" if a.nos else "")
          + (f"  court={a.court}" if a.court else ""))
    if a.court:
        q = f'{q} AND court_id:{a.court}'
    recs, total = pull(q, a.token, nos=a.nos, since=a.since,
                       max_pages=a.max_pages)
    if not recs:
        print("  Nothing found.")
        return 1

    firms = tally(recs, uniq_firms)
    by_court = defaultdict(list)
    for r in recs:
        by_court[r.get("court_id") or "?"].append(r)
    by_court = {c: tally(rs, uniq_firms) for c, rs in by_court.items()}

    print(f"\n  {len(recs)} dockets sampled of {total} total")
    show(firms, "Most active firms", 30)
    if a.by_court:
        for c in sorted(by_court, key=lambda k: -sum(by_court[k].values()))[:6]:
            show(by_court[c], f"Top firms in {c}", 8)
    print("\n  Appearance count is not market share — RECAP coverage is "
          "uneven.\n  Read the ranking, not the numbers.")
    return 0


def cmd_cocounsel(a):
    """Which firms repeatedly appear on the same dockets as this one."""
    print(f"\nCo-appearance network for: {a.name}")
    recs, total = pull(f'firm:("{a.name}")', a.token, nos=a.nos,
                       since=a.since, max_pages=a.max_pages)
    if not recs:
        print("  Nothing found.")
        return 1
    target = norm_firm(a.name)
    co = tally(recs, lambda r: {k: v for k, v in uniq_firms(r).items()
                                if k != target})
    print(f"\n  {len(recs)} dockets sampled of {total} total")
    show(co, "Appeared alongside", 30)
    print("\n  In defense work, repeated co-appearance is a referral "
          "relationship, a shared\n  panel, or a common carrier. All three "
          "are worth knowing about.")
    return 0


def show(counter, title, n):
    """Counts are DOCKETS, not appearances."""
    if not counter:
        return
    print(f"\n  {title}")
    top = counter.most_common(n)
    width = max(c for _, c in top)
    for k, c in top:
        bar = "\u2588" * max(1, round(22 * c / width))
        print(f"    {c:>5}  {bar:<22} {str(k)[:56]}")


def main():
    # Shared options are attached to BOTH the top-level parser and every
    # subcommand, so `panel.py --since 2015 party X` and
    # `panel.py party X --since 2015` both work. Requiring one order is a
    # trap with no upside.
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--token", default=os.environ.get("CL_TOKEN"))
    shared.add_argument("--nos", default="365",
                        help="nature of suit; 365 = personal injury product "
                             "liability. Pass '' for all.")
    shared.add_argument("--since", type=int, default=2015)
    shared.add_argument("--max-pages", dest="max_pages", type=int, default=25,
                        help="pages of 20 dockets each. 25 = 500 dockets. "
                             "Raise for a market scan; each page is ~1.2s.")

    p = argparse.ArgumentParser(description=__doc__, parents=[shared],
            formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", parents=[shared])
    pw = sub.add_parser("why", parents=[shared])
    pw.add_argument("name", nargs="?")

    pf = sub.add_parser("firm", parents=[shared]);      pf.add_argument("name")
    pp = sub.add_parser("party", parents=[shared]);     pp.add_argument("name")
    pc = sub.add_parser("cocounsel", parents=[shared]); pc.add_argument("name")

    pm = sub.add_parser("market", parents=[shared])
    pm.add_argument("--query")
    pm.add_argument("--court")
    pm.add_argument("--by-court", dest="by_court", action="store_true")

    a = p.parse_args()
    if not a.token:
        sys.exit("Need a CourtListener token: --token T, or export CL_TOKEN=T")
    a.nos = a.nos or None
    return {"probe": cmd_probe, "why": cmd_why, "firm": cmd_firm,
            "party": cmd_party, "market": cmd_market,
            "cocounsel": cmd_cocounsel}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
