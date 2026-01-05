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

# Run the scanner
python arbitrage_scanner.py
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

## API Endpoints Used

- Opinion.Trade: `https://proxy.opinion.trade:8443/openapi` (requires API key in `.env`)
- Polymarket Gamma: `https://gamma-api.polymarket.com/events`
- Polymarket CLOB: `https://clob.polymarket.com/book`

## Arbitrage Logic

**Binary markets**: Compare two hedged paths (buy Opinion Yes + Poly No vs buy Poly Yes + Opinion No), report the better one if ROI > threshold.

**Multi-outcome markets**: Check if sum of all ask prices on a single venue is < 1.0 (surebet by buying every outcome).
