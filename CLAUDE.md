# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Arbitrage scanner that detects risk-free trading opportunities between Polymarket and Opinion.Trade prediction markets. Supports binary (Yes/No) and multi-outcome markets using buy-only strategies (no shorting).

## Commands

```bash
# Install dependencies
pip install -r requirements.txt

# Configure API key (creates .env file)
./setup_env.sh

# Run the scanner (one-time)
python arbitrage_scanner.py

# Generate static dashboard (after running scanner)
python dashboard.py

# Run LIVE dashboard (auto-refreshes every 20s)
python live_dashboard.py
# Then open http://localhost:5050
```

## Architecture

Single-file Python application (`arbitrage_scanner.py`) with this flow:

1. **Data Fetching** - `fetch_opinion_markets()` and `fetch_polymarket_events()` pull market data from both exchanges via HTTP (no SDKs)
2. **Event Matching** - `match_events()` uses rapidfuzz to match events across exchanges by normalized title
3. **Orderbook Analysis** - `fetch_opinion_orderbook()` and `fetch_polymarket_orderbook()` get live pricing
4. **Arbitrage Detection** - `calculate_binary_arbitrage()` computes hedged ROI for binary markets; multi-outcome logic is inline in `main()`
5. **Output** - Results printed to console and saved to `arbs.csv`

## Key Configuration (top of arbitrage_scanner.py)

- `ARB_THRESHOLD_PCT` - Minimum ROI% to report (default: 3.0)
- `FUZZY_MATCH_THRESHOLD` - Match score threshold for event pairing (default: 85)
- `MAX_DEPTH_USDC` - Max orderbook depth to consider per leg (default: 1000)
- `OPINION_RATE_LIMIT_DELAY` - Delay between Opinion API calls (default: 0.07s)

## Fee Configuration

- **Polymarket**: 0% trading fees
- **Opinion.Trade**: 0-2% taker-only fees, formula: `topic_rate × price × (1-price)`, min $0.50
  - `OPINION_BASE_TOPIC_RATE` - Base fee rate (default: 0.08 / 8%)
  - `OPINION_MIN_FEE_USD` - Minimum fee per trade (default: $0.50)

## API Endpoints Used

- Opinion.Trade: `https://proxy.opinion.trade:8443/openapi` (requires API key in `.env`)
- Polymarket Gamma: `https://gamma-api.polymarket.com/events`
- Polymarket CLOB: `https://clob.polymarket.com/book`

## Arbitrage Strategies

**Binary markets**: Compare two hedged paths (buy Opinion Yes + Poly No vs buy Poly Yes + Opinion No), including Opinion fees in ROI calculation.

**Multi-outcome markets** (3 strategies checked):
1. **Single-venue Opinion**: Buy all outcomes on Opinion if sum < 1.0 (includes fees)
2. **Single-venue Polymarket**: Buy all outcomes on Polymarket if sum < 1.0 (no fees)
3. **Cross-venue**: Match outcomes across venues, buy each at cheaper venue, report if combined cost < 1.0

## Mutual Exclusivity Detection

Multi-outcome surebets only work when outcomes are **mutually exclusive** (exactly one wins). The scanner filters out non-exclusive patterns:

**Rejected (non-exclusive):**
- Nested time windows: `"March 31, 2026"`, `"June 30, 2026"` - both could pay if event happens early
- Cumulative thresholds: `"$200M"`, `"$400M"`, `"$600M"` - higher values include lower ones
- "By/before" dates: `"by Q1"`, `"by Q2"` - cumulative deadlines

**Accepted (exclusive):**
- Discrete choices: `"Team A"`, `"Team B"`, `"Team C"` - exactly one winner
- Non-overlapping ranges: `"$0-$50k"`, `"$50k-$100k"` - mutually exclusive buckets

See `are_outcomes_mutually_exclusive()` for detection logic.
