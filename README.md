# Polymarket/Opinion.Trade Arbitrage Scanner

A Python application that scans both **Polymarket** and **Opinion.Trade** for matching markets and detects **risk-free arbitrage** opportunities using **direct HTTP requests** (no SDKs).

## Key Features

- ✅ **No SDKs** – Uses raw HTTP requests against:
  - Opinion.Trade OpenAPI via a proxy endpoint (`https://proxy.opinion.trade:8443/openapi`)
  - Polymarket Gamma API (`/events`) and CLOB API (`/book`)
- ✅ **Binary & Multi‑Outcome Support**
  - **Binary**: Yes/No markets on both venues
  - **Multi‑outcome**: categorical / multi‑outcome events (e.g. "Who will win?", "Which asset will be higher?", etc.)
- ✅ **Fee-Aware Calculations** – Accounts for Opinion.Trade's 0-2% taker fees in ROI calculations (Polymarket has 0% fees)
- ✅ **Mutual Exclusivity Detection** – Filters out false positives from non-exclusive outcomes (nested time windows, cumulative thresholds)
- ✅ **Event‑level Matching** – Groups Polymarket markets by `event.id` and Opinion by `marketId`, then matches events cross‑exchange by normalized titles using `rapidfuzz`.
- ✅ **Fuzzy Matching** – Uses `rapidfuzz.process.extractOne` + `fuzz.token_set_ratio` with a configurable threshold to map similar event titles across sites.
- ✅ **Real‑time Orderbook Analysis** – Pulls live CLOB orderbooks and Opinion token orderbooks; computes effective best‑ask and depth (USDC) up to a configurable `MAX_DEPTH_USDC`.
- ✅ **Buy‑Only Arbitrage Logic** – Fully respects the constraint that you can only **buy** Yes/No tokens (no naked short selling).
- ✅ **Multi‑Outcome SureBets** – Detects cases where the **sum of all ask prices** for an event on a single venue is **< 1.0**, allowing a pure buy‑side surebet.
- ✅ **Cross-Venue Multi-Outcome** – Finds opportunities by buying each outcome at the cheaper venue across both exchanges.
- ✅ **Rate Limiting & Retries** – Uses `tenacity` with exponential backoff and a small per‑request delay to respect API limits.
- ✅ **Live Dashboard** – Auto-refreshing web dashboard with configurable refresh interval and ROI threshold.
- ✅ **CSV Export + Pretty Console Output** – Results are printed as a formatted table and persisted to `arbs.csv`.

## Current Arbitrage Logic

### 1. Binary Markets (Yes/No)

For each matched binary event:

1. **Match events** between Opinion and Polymarket via fuzzy title matching.
2. Extract the **Yes/No token IDs**:
   - Opinion: `outcomes = {"Yes": yesTokenId, "No": noTokenId}` from `/market`.
   - Polymarket: parse `clobTokenIds` + `outcomes` to identify which token is "Yes" and which is "No" (by outcome label containing "yes"/"no"), with a fallback to the first/second token if needed.
3. Fetch **orderbooks** for four tokens:
   - Opinion: `fetch_opinion_orderbook(yesTokenId)`, `fetch_opinion_orderbook(noTokenId)` – both return `best_bid`, `best_ask`, and `bid/ask_depth_usdc` using only top ~20 levels and capping depth at `MAX_DEPTH_USDC`.
   - Polymarket: `fetch_polymarket_orderbook(token_id)` via `/book?token_id=...&limit=20` – same structure (best bid/ask + depth up to `MAX_DEPTH_USDC`).
4. Compute **hedged buy‑side ROI** under the constraint *"can only buy Yes or No"*:

   ```text
   Path A: Buy Opinion YES + Buy Polymarket NO
   cost_A  = ask_OP_YES + ask_PM_NO
   ROI_A%  = (1 - cost_A) * 100      # must be > ARB_THRESHOLD_PCT
   depth_A = min(depth_OP_YES_ask, depth_PM_NO_ask)

   Path B: Buy Polymarket YES + Buy Opinion NO
   cost_B  = ask_PM_YES + ask_OP_NO
   ROI_B%  = (1 - cost_B) * 100
   depth_B = min(depth_PM_YES_ask, depth_OP_NO_ask)
   ```

5. The script keeps **only the better of Path A vs B**, and only if `ROI% > ARB_THRESHOLD_PCT`.
6. All binary opportunities are reported with:
   - `ROI %` – the computed hedged return on capital
   - `total_cost` – sum of the two ask prices (per contract)
   - `tradeable_usdc` – approximate max notional at those prices
   - `arb_strategy` – e.g. `"Buy Opinion Yes + Buy Poly No"`
   - `prices` – e.g. `"O_Y_Ask=0.0180, P_NO_Ask=0.9220"`

### 2. Multi‑Outcome Markets (SureBets, Buy‑Only)

For matched **multi‑outcome** events (e.g. "Which team will win?", "Who will be president?"), the script enforces the same buy‑only constraint and looks for **sum‑of‑asks < 1.0** on a single venue:

1. **Opinion.Trade multi‑outcome**:
   - From `/market` with `marketType=1`, extract `childMarkets`, each with its own `marketTitle`, `yesTokenId`, and `volume`.
   - Build `outcomes = {child_title: yesTokenId}` and sum asks:
     ```python
     for each outcome token t in outcomes.values():
         ob = fetch_opinion_orderbook(t)
         sum_asks += ob["best_ask"]
         min_depth = min(min_depth, ob["ask_depth_usdc"])
     ```
   - If `sum_asks < 1.0`, we have a **surebet** by buying every outcome on Opinion; ROI% = `(1 - sum_asks) * 100`.

2. **Polymarket multi‑outcome**:
   - For each event, parse all its markets’ `clobTokenIds` and `outcomes` arrays; each outcome label maps to a token ID.
   - Sum the best‑ask prices across **all outcomes** in the event on Polymarket exactly as above.

3. Any multi‑outcome opportunity with `ROI % > ARB_THRESHOLD_PCT` is reported as:
   - `arb_strategy`: e.g. `"Buy all 8 outcomes on Polymarket"` or `"Buy all 3 outcomes on Opinion"`
   - `prices`: `Opinion_sum_asks=0.9470` or `Poly_sum_asks=0.5750`
   - `tradeable_usdc`: min ask‑side depth across all outcomes (capped at `MAX_DEPTH_USDC`).

> **Important:** There is **no selling/shorting** in multi‑outcome logic anymore – we do not use best bids or any "sell" leg. Only pure buy‑side coverage of all outcomes.

## Configuration

At the top of `arbitrage_scanner.py` you can tweak:

- `ARB_THRESHOLD_PCT` – **minimum ROI%** to report (default: `1.0`)
- `FUZZY_MATCH_THRESHOLD` – minimum fuzzy match score (0–100) for event titles (default: `85`)
- `MAX_DEPTH_USDC` – maximum notional per leg to consider when computing depth (default: `1000`)
- `OPINION_RATE_LIMIT_DELAY` – delay between Opinion API calls (default: `0.07s`)

### Fee Configuration

- **Polymarket**: 0% trading fees
- **Opinion.Trade**: 0-2% taker fees
  - Formula: `topic_rate × price × (1-price)`, minimum $0.50
  - `OPINION_BASE_TOPIC_RATE` – base fee rate (default: `0.08` / 8%)
  - `OPINION_MIN_FEE_USD` – minimum fee per trade (default: `$0.50`)

## Installation & Usage

1. **Install dependencies**

   ```bash
   pip install -r requirements.txt
   ```

2. **Configure Opinion.Trade API key**

   Create a `.env` file in the project root:

   ```bash
   echo "OPINION_API_KEY=your_api_key_here" > .env
   ```

3. **Run the scanner** (one-time scan)

   ```bash
   python arbitrage_scanner.py
   ```

4. **Run the live dashboard** (auto-refreshing web UI)

   ```bash
   python live_dashboard.py
   # Then open http://localhost:5050
   ```

   Features:
   - Auto-refreshes every 30 seconds (configurable)
   - Adjustable ROI threshold via web UI
   - Shows "X seconds ago" for last update
   - Force refresh button

5. **Generate static dashboard** (after running scanner)

   ```bash
   python dashboard.py
   # Opens dashboard.html in browser
   ```

6. **Inspect results**
   - The scanner prints a sorted table of all detected opportunities.
   - Results are saved to `arbs.csv` for further analysis.

## Output Columns

For each opportunity, the output includes:

- `title` – Event/market title (truncated in console for readability)
- `type` – `binary` or `multi-outcome`
- `ROI %` – percentage return on capital for the hedged buy strategy
- `total_cost` – sum of all purchased leg prices (per full $1 notional)
- `tradeable_usdc` – approximate maximum notional you can put on at current orderbook depth
- `arb_strategy` – textual description of what to buy where (e.g., `Buy Opinion Yes + Buy Poly No` or `Buy all 3 outcomes on Opinion`)
- `prices` – human‑readable summary of the relevant ask prices (and, for multi‑venue surebets, sum of asks)
- `opinion_id`, `poly_id` – underlying event/market identifiers
- `time_to_exp_days` – days until the event’s deadline (if available; `NaN` when no valid deadline from either venue)
- `match_score` – fuzzy match score (0–100) between the two event titles

## Git & Deployment Notes

- A `.gitignore` is provided that excludes sensitive/local files:
  - `.env` (contains your `OPINION_API_KEY`)
  - `setup_env.sh` (helper script that may embed your key)
  - `arbs.csv` (output data)
  - `__pycache__/`, `*.pyc`
- This repository is set up to be pushed to GitHub and does **not** track any secrets.

## Mutual Exclusivity Detection

Multi-outcome surebets only work when outcomes are **mutually exclusive** (exactly one wins). The scanner automatically filters out non-exclusive patterns to avoid false positives:

**Rejected (non-exclusive):**
- Nested time windows: `"March 31, 2026"`, `"June 30, 2026"` – both could pay if event happens early
- Cumulative thresholds: `"$200M"`, `"$400M"`, `"$600M"` – higher values include lower ones
- "By/before" dates: `"by Q1"`, `"by Q2"` – cumulative deadlines

**Accepted (exclusive):**
- Discrete choices: `"Team A"`, `"Team B"`, `"Team C"` – exactly one winner
- Non-overlapping ranges: `"$0-$50k"`, `"$50k-$100k"` – mutually exclusive buckets

See `are_outcomes_mutually_exclusive()` in `arbitrage_scanner.py` for detection logic.

## Limitations & Next Steps

- The scanner currently **only detects** opportunities and prints them; it does not auto‑trade.
- API rate limits can cause scans to take 4-5 minutes.
- If you want to extend it to support structured products (e.g., two‑outcome baskets, conditional spreads), you can layer that on top of the existing orderbook + matching infrastructure.
