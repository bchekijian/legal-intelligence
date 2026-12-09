# Litigation Intelligence

Business development intelligence for defense law firms, built from public federal court records.

Which firms defend a company, who they work alongside, and which plaintiff firms are running each mass tort usually lives in people's heads. Most of it is also in public court records. These tools pull it out of [CourtListener](https://www.courtlistener.com/)'s federal docket data and turn it into lists a business development team can use.

**[See the J&J and talc example →](https://bchekijian.github.io/legal-intelligence/)**

## What it answers

| Question | Tool |
|---|---|
| Which firms have defended this company, and where? | `counsel.py` |
| Where has this firm appeared, and who are its usual co-counsel? | `panel.py` |
| Who leads the plaintiff side of each mass-tort MDL? | `leadership.py` |

**How a defense firm uses it:**
- See which firms hold a company's defense work before you pitch it
- See which plaintiff firms are driving a litigation your client has been named in
- Spot plaintiff firms that keep showing up together across mass torts

## Example: who defends Johnson & Johnson

`counsel.py "Johnson & Johnson" --since 2015 --max-dockets 20` across J&J and its subsidiaries (Ethicon, Janssen, DePuy, McNeil, LTL Management) in recent federal product-liability cases:

| Firm | Cases (of 15) |
|---|---|
| Barnes & Thornburg LLP | 10 |
| King & Spalding; Kirkland & Ellis; Locke Lord; Skadden; Tucker Ellis | 2 each |
| 10 other firms, including Faegre Drinker, Nelson Mullins, and Shook Hardy & Bacon | 1 each |

One firm holds most of the work, with a long tail of national and regional firms. That kind of pattern is what a BD team looks for before pitching. Full results are in [`data/results/jj_defense.json`](data/results/jj_defense.json).

## Example: J&J Talcum Powder (MDL 2738), plaintiff side

`leadership.py map --mdl talc` pulls the court-appointed plaintiff leadership from the MDL's master docket:

| Role | Firms |
|---|---|
| Lead counsel | Ashcraft & Gerel; Beasley Allen; Blood Hurst & O'Rearden |
| Liaison counsel | Cohen Placitella & Roth |
| Executive committee | Burns Charest; Golomb Legal; The Lanier Law Firm; NSPR Law Service (Napoli Shkolnik) |
| Steering committee | 10 firms, including Motley Rice, Grant & Eisenhofer, and Levin Sedran & Berman |

Saved results for talc, paraquat and Uber are in [`data/results/`](data/results/).

## Setup

Requires Python 3 and a free CourtListener API token ([sign up here](https://www.courtlistener.com/sign-in/)).

```bash
pip3 install -r requirements.txt
export CL_TOKEN=your_token_here   # never commit this
```

## Usage

```bash
# Who defended a company
python3 counsel.py "Johnson & Johnson" --since 2015

# Where a firm appears, and its co-counsel
python3 panel.py firm "Nelson Mullins"
python3 panel.py cocounsel "Nelson Mullins"

# Plaintiff leadership in mass-tort MDLs
python3 leadership.py map --mdl talc
python3 leadership.py map --all
python3 leadership.py firms                  # firms ranked across every MDL mapped
python3 leadership.py firm "Beasley Allen"   # one firm's footprint
```

API responses are cached in `.cl_cache/`, so repeat runs don't spend your request quota.

## Files

- `counsel.py`: which firms represented which side for a given company
- `panel.py`: a firm's appearances and co-counsel relationships
- `leadership.py`: plaintiff leadership across MDLs
- `mdls.json`: the MDLs to map (JPML number, name, pending actions)
- `firm_aliases.json`: hand-curated name variants so one firm isn't counted as several
- `data/results/`: saved results (J&J defense counsel, plus talc, paraquat and Uber leadership maps)
- `build_page.py`: rebuilds the results page from `data/results/`
- `docs/`: the results page

## Limits

- **Coverage is incomplete.** CourtListener's RECAP archive is crowdsourced from PACER and skews toward prominent cases. If a firm doesn't appear, that doesn't mean it wasn't involved. Treat results as a floor, not a census.
- **Firm names are messy.** They come from free-text attorney contact blocks, so matching is approximate. Check a few raw results (`counsel.py --dump`) before trusting totals, and add variants to `firm_aliases.json` as you find them.
- **Check which side each firm is on.** `leadership.py` reads roles from the master docket, and in some MDLs (Bair Hugger, Cook IVC Filters) it tags defense counsel as plaintiff leadership. Review each map before relying on it.
- **Pending-action counts** in `mdls.json` are from JPML statistics as of March 2026.

Built with [Claude](https://claude.ai). Data from [CourtListener](https://www.courtlistener.com/), a project of Free Law Project.
