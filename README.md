# Litigation Intelligence

Business development intelligence for defense law firms, built from public federal court records.

Which firms defend a company, and which plaintiff firms are running each mass tort, usually lives in people's heads. Most of it is also in public court records. These tools pull it out of [CourtListener](https://www.courtlistener.com/)'s federal docket data and publish it as a searchable explorer.

**[Open the explorer →](https://bchekijian.github.io/legal-intelligence/)**

## The explorer

- **Litigation landscape:** ten federal MDLs chosen across toxic torts (talc, PFAS, paraquat), products liability (hair relaxer, Depo-Provera, GLP-1, hernia mesh, Bard ports) and tech & AI (social media addiction, OpenAI copyright), with court, judge and December 2026 case counts
- **Insights:** where the cases are by sector, how much of each litigation is still unresolved, which companies' defense panels are locked in or open, which defense firms span multiple clients, which plaintiff firms lead across litigations, and a watchlist of state-court litigation (silica, ChatGPT injury) the federal tools can't map
- **Company view:** which firms defend a company, and how concentrated the work is
- **Litigation view:** court-appointed plaintiff leadership (lead counsel, liaison, executive and steering committees)
- **Firm view:** everywhere a firm appears, on either side
- **Search** across litigations, companies and firms

Mapped so far: **Johnson & Johnson** (defense counsel), plus plaintiff leadership for **J&J Talcum Powder**, **Paraquat** and **Uber**.

## Example: who defends Johnson & Johnson

Across 15 recent federal product-liability cases against J&J and its subsidiaries (Ethicon, Janssen, DePuy, McNeil, LTL Management):

| Firm | Cases (of 15) |
|---|---|
| Barnes & Thornburg LLP | 10 |
| King & Spalding; Kirkland & Ellis; Locke Lord; Skadden; Tucker Ellis | 2 each |
| 10 other firms, including Faegre Drinker, Nelson Mullins, and Shook Hardy & Bacon | 1 each |

One firm holds most of the work, with a long tail of national and regional firms. That pattern is what a BD team looks for before pitching.

## Example: J&J Talcum Powder (MDL 2738), plaintiff side

| Role | Firms |
|---|---|
| Lead counsel | Ashcraft & Gerel; Beasley Allen; Blood Hurst & O'Rearden |
| Liaison counsel | Cohen Placitella & Roth |
| Executive committee | Burns Charest; Golomb Legal; The Lanier Law Firm; NSPR Law Service (Napoli Shkolnik) |
| Steering committee | 10 firms, including Motley Rice, Grant & Eisenhofer, and Levin Sedran & Berman |

## Setup

Requires Python 3 and a free CourtListener API token ([sign up here](https://www.courtlistener.com/sign-in/)).

```bash
pip3 install -r requirements.txt
export CL_TOKEN=your_token_here   # keep it on your machine; never commit it
```

The explorer itself needs no token. It's a static page built from saved results.

## Filling the whole explorer

One command maps plaintiff leadership for every MDL in `mdls.json` and defense counsel for all 18 companies in `companies.json`, then rebuilds the page:

```bash
caffeinate -i python3 update_all.py
```

`caffeinate` keeps a Mac awake while it runs. CourtListener limits requests per hour, so the script waits out the limit and continues on its own. A full run takes about a day. Stopping and re-running is safe, since everything already fetched is cached. Use `--max-dockets 10` for a faster, smaller sample, or `--only "3M"` for one company.

Before publishing, check the warnings it prints (`CHECK …`) and skim each new leadership map for defense firms listed by mistake. MDLs known to have that problem are listed under `skip_leadership` in `companies.json`.

## Adding one company or MDL

**A company's defense counsel**
```bash
python3 counsel.py "3M" --since 2015
python3 export_defense.py "3M" --match "3m company|3m|aearo"
python3 build_page.py
```

**An MDL's plaintiff leadership** (any key in `mdls.json`)
```bash
python3 leadership.py map --mdl roundup
cp .cl_cache/lead_roundup.json data/results/roundup.json
python3 build_page.py
```

Then upload the changed files in `data/results/` and `docs/index.html` to GitHub. CourtListener limits requests per hour. If a run stops partway, wait and run the same command again. Everything already fetched is cached.

## Other tools

```bash
python3 panel.py firm "Nelson Mullins"        # where a firm appears
python3 panel.py cocounsel "Nelson Mullins"   # who it works alongside
python3 leadership.py firms                   # plaintiff firms ranked across every MDL mapped
```

## Files

- `counsel.py`: which firms represented which side for a given company
- `export_defense.py`: saves a company's defense counsel for the explorer (reads the local cache only)
- `leadership.py`: plaintiff leadership across MDLs
- `panel.py`: a firm's appearances and co-counsel relationships
- `update_all.py`: maps every MDL and company, then rebuilds the page
- `companies.json`: companies to map, their subsidiaries, and MDLs held back for review
- `build_page.py`: rebuilds the explorer (`docs/index.html`)
- `mdls.json`: the MDLs tracked (JPML number, court, judge, pending and total cases)
- `litigation_info.json`: defendants, sector and summary for each MDL
- `firm_aliases.json`: hand-curated name variants so one firm isn't counted as several
- `data/results/`: saved maps

## Limits

- **Coverage is incomplete.** CourtListener's RECAP archive is crowdsourced from PACER and skews toward prominent cases. Treat results as a floor, not a census.
- **Firm names are messy.** They come from free-text attorney contact blocks. Check results before relying on them, and add variants to `firm_aliases.json` as you find them.
- **Check which side each firm is on.** In some MDLs (Bair Hugger, Cook IVC Filters), `leadership.py` tags defense counsel as plaintiff leadership. Review each map before publishing it.
- **Pending-case counts** come from the JPML report dated December 1, 2026. Update `pending` and `total` in `mdls.json` from each month's report to keep the lifecycle view current.

Built with [Claude](https://claude.ai). Data from [CourtListener](https://www.courtlistener.com/), a project of Free Law Project.
