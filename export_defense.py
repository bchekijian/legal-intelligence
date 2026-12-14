#!/usr/bin/env python3
"""
export_defense.py: save a company's defense counsel for the explorer page.

Run counsel.py first so the court records are cached, then:

    python3 export_defense.py "Johnson & Johnson" \
        --match "johnson & johnson|johnson and johnson|ethicon|janssen|depuy|mcneil|ltl management"

--match lists the company's names and subsidiaries (a regular expression,
case-insensitive). The script reads only the local cache (.cl_cache/), makes
no network calls, and writes data/results/defense_<slug>.json. Then run
build_page.py to update the page.
"""

import argparse
import glob
import json
import os
import re
from collections import Counter, defaultdict

import counsel as C


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("company", help="display name, e.g. \"Johnson & Johnson\"")
    ap.add_argument("--match", help="regex of party names to count (default: the company name)")
    ap.add_argument("--note", default="", help="optional note shown on the page")
    a = ap.parse_args()

    pattern = re.compile(a.match or re.escape(a.company), re.I)

    parties, attorneys = {}, {}
    for fp in glob.glob(os.path.join(C.CACHE_DIR if hasattr(C, "CACHE_DIR") else ".cl_cache", "*.json")):
        try:
            with open(fp, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for r in data.get("results") or []:
            if "party_types" in r:
                parties[r["id"]] = r
            elif "contact_raw" in r:
                pids = set()
                for pr in r.get("parties_represented") or []:
                    if isinstance(pr, dict):
                        pid = pr.get("party_id") or C.id_from_uri(pr.get("party"))
                    else:
                        pid = C.id_from_uri(pr)
                    if pid:
                        pids.add(pid)
                attorneys[r["id"]] = (r.get("name") or "", r.get("contact_raw") or "", pids)

    firms, names, dockets = defaultdict(set), defaultdict(Counter), set()
    for name, contact, pids in attorneys.values():
        firm = C.firm_from_contact(contact, name)
        if not firm:
            continue
        key = C.norm_firm(firm)
        for pid in pids:
            p = parties.get(pid)
            if not p or not pattern.search(p.get("name") or ""):
                continue
            if C.side_of(C.party_type(p)) != "defendant":
                continue
            pts = p.get("party_types") or [{}]
            dk = pts[0].get("docket_id")
            firms[key].add(dk)
            names[key][firm] += 1
            dockets.add(dk)

    if not dockets:
        print("No cached defense appearances matched. Run counsel.py for this company first.")
        return

    aliases = C.load_aliases()
    rows = []
    for key, dks in firms.items():
        display = None
        for variant, canon in aliases.items():
            if C._base_norm(canon) == key:
                display = canon
                break
        if not display:
            display = names[key].most_common(1)[0][0]
        rows.append({"firm": display, "dockets": len(dks)})
    rows.sort(key=lambda r: (-r["dockets"], r["firm"].lower()))

    out = {
        "party": a.company,
        "match": pattern.pattern,
        "note": a.note,
        "source": "CourtListener RECAP; federal product-liability cases (nature of suit 365)",
        "dockets": len(dockets),
        "firms": rows,
    }
    os.makedirs("data/results", exist_ok=True)
    path = f"data/results/defense_{slugify(a.company)}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"Wrote {path}: {len(rows)} firms across {len(dockets)} cases.")


if __name__ == "__main__":
    main()
