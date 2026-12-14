#!/usr/bin/env python3
"""
update_all.py: fill the whole explorer in one go.

    caffeinate -i python3 update_all.py

Steps:
  1. Plaintiff leadership for every MDL in mdls.json (leadership.py)
  2. Defense counsel for every company in companies.json (counsel.py + export_defense.py)
  3. Rebuild the page (build_page.py)

CourtListener allows 50 requests an hour and 125 a day. When the hourly limit
is hit, this script waits and carries on. When the daily allowance is used up,
it rebuilds the page with what's saved and stops, telling you when it resets. Everything fetched is cached, so stopping (Ctrl-C) and re-running
is safe and skips what's already done.

Options:
  --max-dockets N   cases sampled per company (default 10; more = slower)
  --only "3M"       run one company only
  --skip-leadership / --skip-defense   run only one half
  --no-wait         don't wait out the hourly limit; just move on
"""

import argparse
import json
import re
import os
import shutil
import subprocess
import sys
import time

WAIT_MINUTES = 62
LIMIT_SIGNS = ("quota is exhausted", "rate limited", "Stopping after")


def log(msg):
    print(f"[{time.strftime('%H:%M')}] {msg}", flush=True)


def daily_left(py):
    """(remaining, reset time) for CourtListener's daily allowance, or (None, None)."""
    import re
    from datetime import datetime
    p = subprocess.run([py, "leadership.py", "budget"], capture_output=True, text=True)
    m = re.search(r'"rate":\s*"\d+/day".*?"remaining":\s*(\d+).*?"reset_at":\s*"([^"]+)"',
                  p.stdout or "", re.S)
    if not m:
        return None, None
    try:
        reset = datetime.fromisoformat(m.group(2)).astimezone().strftime("%-I:%M %p on %b %-d")
    except Exception:
        reset = m.group(2)
    return int(m.group(1)), reset


def stop_for_today(py):
    left, reset = daily_left(py)
    if left is not None and left < 5:
        log(f"Daily CourtListener allowance used up. It resets at {reset}.")
        log("Rebuilding the page with what's saved so far.")
        subprocess.run([py, "build_page.py"])
        log("Run the same command again after the reset to continue. Saved work is kept.")
        sys.exit(0)


def run(cmd, wait):
    """Run a command; if it hit the hourly limit, wait and run it again."""
    for attempt in range(1, 5):
        log("$ " + " ".join(cmd))
        p = subprocess.run(cmd, capture_output=True, text=True)
        out = (p.stdout or "") + (p.stderr or "")
        tail = "\n".join(out.strip().splitlines()[-6:])
        if tail:
            print("    " + tail.replace("\n", "\n    "), flush=True)
        if not any(s in out for s in LIMIT_SIGNS):
            return out
        stop_for_today(sys.executable)
        if not wait:
            log("Hit the hourly limit; moving on (re-run later to finish).")
            return out
        log(f"Hit CourtListener's hourly limit. Waiting {WAIT_MINUTES} minutes, then continuing "
            f"(attempt {attempt}/4).")
        time.sleep(WAIT_MINUTES * 60)
    return out


def check_sides():
    """Warn if a firm listed as plaintiff leadership also defends a mapped company."""
    import glob
    defense = {}
    for fp in glob.glob("data/results/defense_*.json"):
        d = json.load(open(fp, encoding="utf-8"))
        for f in d["firms"]:
            defense[f["firm"].lower().replace(",", "").replace(".", "")] = d["party"]
    for fp in glob.glob("data/results/*.json"):
        if os.path.basename(fp).startswith("defense_"):
            continue
        d = json.load(open(fp, encoding="utf-8"))
        if not isinstance(d.get("firms"), dict):
            continue  # not a leadership map (e.g. an old defense file)
        for f in d["firms"].values():
            k = f["display"].lower().replace(",", "").replace(".", "")
            if k in defense:
                log(f"CHECK {os.path.basename(fp)}: {f['display']} is listed as plaintiff leadership "
                    f"but also defends {defense[k]}. Confirm before publishing.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-dockets", type=int, default=10)
    ap.add_argument("--only")
    ap.add_argument("--skip-leadership", action="store_true")
    ap.add_argument("--skip-defense", action="store_true")
    ap.add_argument("--no-wait", action="store_true")
    a = ap.parse_args()

    if not os.environ.get("CL_TOKEN"):
        sys.exit("CL_TOKEN isn't set. Add your CourtListener token first (see README).")

    py = sys.executable
    wait = not a.no_wait
    cfg = json.load(open("companies.json", encoding="utf-8"))
    skip = {k for k in cfg.get("skip_leadership", {}) if not k.startswith("_")}
    mdls = [k for k in json.load(open("mdls.json", encoding="utf-8")) if not k.startswith("_")]
    os.makedirs("data/results", exist_ok=True)

    stop_for_today(py)

    if not a.skip_leadership and not a.only:
        log(f"Step 1 of 3: plaintiff leadership for {len(mdls)} MDLs")
        for key in mdls:
            if key in skip:
                log(f"Skipping {key}: flagged for review in companies.json")
                continue
            dest = f"data/results/{key}.json"
            if os.path.exists(dest):
                log(f"{key}: already saved")
                continue
            run([py, "leadership.py", "map", "--mdl", key], wait)
            src = os.path.join(".cl_cache", f"lead_{key}.json")
            if os.path.exists(src):
                shutil.copy(src, dest)
                log(f"{key}: saved. Check that every firm listed is plaintiff counsel.")
            else:
                log(f"{key}: no leadership found (the docket may not list it)")

    if not a.skip_defense:
        companies = [c for c in cfg["companies"] if not a.only or c["name"].lower() == a.only.lower()]
        log(f"Step 2 of 3: defense counsel for {len(companies)} companies")
        for c in companies:
            slug = re.sub(r"[^a-z0-9]+", "-", c["name"].lower()).strip("-")
            if os.path.exists(f"data/results/defense_{slug}.json") and not a.only:
                log(f"{c['name']}: already saved")
                continue
            run([py, "counsel.py", c["search"], "--since", "2015", "--max-dockets", str(a.max_dockets),
                 "--nos", c.get("nos", "365")], wait)
            run([py, "export_defense.py", c["name"], "--match", c["match"],
                 "--note", f"Sample of up to {a.max_dockets} recent federal "
                           f"{'copyright' if c.get('nos') == '820' else 'product-liability'} cases, 2015 onward."], wait)

    check_sides()

    log("Step 3 of 3: rebuilding the page")
    run([py, "build_page.py"], False)
    log("Done. Upload data/results/ and docs/index.html to GitHub.")


if __name__ == "__main__":
    main()
