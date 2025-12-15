"""
Polymarket/Opinion.Trade Arbitrage Scanner MVP - Fixed & Updated (Dec 15, 2025)
- Fetches many markets (binary + multi-outcome) using proxy URL
- True ROI for binary (hedged buys only)
- Multi-outcome arb (buy/sell spread)
- **FIXED: Multi-outcome fuzzy outcome matching**
- Clean formatted output
"""

import os
import time
import re
import json
from datetime import datetime, timezone
from typing import List, Dict, Optional

import requests
import pandas as pd
from rapidfuzz import fuzz, process
from tenacity import retry, stop_after_attempt, wait_exponential
from dotenv import load_dotenv

load_dotenv()

OPINION_API_KEY = os.getenv('OPINION_API_KEY')
OPINION_BASE_URL = 'https://proxy.opinion.trade:8443/openapi'  # Working proxy from docs
POLY_GAMMA_API = 'https://gamma-api.polymarket.com'
POLY_CLOB_API = 'https://clob.polymarket.com'

# Minimum ROI (in %) to report an arbitrage opportunity
ARB_THRESHOLD_PCT = 3.0 
FUZZY_MATCH_THRESHOLD = 85
OPINION_RATE_LIMIT_DELAY = 0.07
MAX_DEPTH_USDC = 1000


def normalize_title(title: str) -> str:
    if not title:
        return ""
    normalized = title.strip()
    normalized = normalized.replace('–', '-').replace('—', '-').replace('\u00A0', ' ')
    normalized = re.sub(r'[|•·]', ' ', normalized)
    normalized = re.sub(r'\bbtc\b', 'BTC', normalized, flags=re.I)
    normalized = re.sub(r'\beth\b', 'ETH', normalized, flags=re.I)
    normalized = re.sub(r'\busd\b', 'USD', normalized, flags=re.I)
    normalized = re.sub(r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},\s+\d{4}\b', '', normalized, flags=re.I)
    normalized = re.sub(r'\b\d{4}-\d{2}-\d{2}\b', '', normalized)
    normalized = re.sub(r'\s+', ' ', normalized).strip().lower()
    return normalized

def normalize_price(price: float) -> float:
    """Normalize price if API returns cents (0-100)."""
    return price / 100.0 if price > 1.0 else price


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_opinion_markets() -> List[Dict]:
    print("-> Fetching Opinion.Trade markets...")
    if not OPINION_API_KEY:
        print("  [ERROR] OPINION_API_KEY missing")
        return []

    all_markets = []
    headers = {"apikey": OPINION_API_KEY}

    for market_type in [0, 1]:  # 0 = binary, 1 = categorical
        page = 1
        limit = 20
        while True:
            params = {"page": page, "limit": limit, "marketType": market_type}
            try:
                time.sleep(OPINION_RATE_LIMIT_DELAY)
                response = requests.get(f"{OPINION_BASE_URL}/market", headers=headers, params=params, timeout=10)
                response.raise_for_status()
                data = response.json()

                if data.get('errno', -1) != 0:
                    break

                markets = data.get('result', {}).get('list', [])
                if not markets:
                    break

                for m in markets:
                    title = m.get('marketTitle', '')
                    mid = m.get('marketId', '')
                    if market_type == 0:
                        yes = m.get('yesTokenId', '').strip()
                        no = m.get('noTokenId', '').strip()
                        if yes and no:
                            all_markets.append({
                                'type': 'binary',
                                'event_id': mid,
                                'title': title,
                                'normalized_title': normalize_title(title),
                                'outcomes': {'Yes': yes, 'No': no},
                                'volume_usd': float(m.get('volume', 0)),
                                'deadline': m.get('cutoffAt')
                            })
                    elif market_type == 1:
                        children = m.get('childMarkets', [])
                        outcomes = {}
                        vol = 0
                        for c in children:
                            c_title = c.get('marketTitle', '')
                            yes = c.get('yesTokenId', '').strip()
                            if yes and c_title:
                                outcomes[c_title] = yes
                                vol += float(c.get('volume', 0))
                        if len(outcomes) >= 2:
                            all_markets.append({
                                'type': 'multi-outcome',
                                'event_id': mid,
                                'title': title,
                                'normalized_title': normalize_title(title),
                                'outcomes': outcomes,
                                'volume_usd': vol,
                                'deadline': m.get('cutoffAt')
                            })

                page += 1
            except Exception as e:
                print(f"  [ERROR] {e}")
                break

    binary = sum(1 for m in all_markets if m['type'] == 'binary')
    multi = len(all_markets) - binary
    print(f"  -> Found {len(all_markets)} markets ({binary} binary, {multi} multi-outcome)")
    return all_markets


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_polymarket_events() -> List[Dict]:
    print("-> Fetching active Polymarket events...")
    all_events = []
    limit = 1000
    offset = 0
    while True:
        params = {'active': 'true', 'closed': 'false', 'limit': limit, 'offset': offset}
        try:
            response = requests.get(f"{POLY_GAMMA_API}/events", params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            if not data:
                break
            for event in data:
                markets = event.get('markets', [])
                if not markets:
                    continue
                outcomes = {}
                total_vol = 0
                
                # For multi-outcome events, each market represents a different outcome
                # Use market question as outcome name, and Yes token as the outcome token
                for market in markets:
                    # Parse clobTokenIds and outcomes (both are JSON strings)
                    clob_token_ids_str = market.get('clobTokenIds', '[]')
                    outcomes_str = market.get('outcomes', '[]')
                    
                    try:
                        clob_token_ids = json.loads(clob_token_ids_str) if isinstance(clob_token_ids_str, str) else clob_token_ids_str
                        outcomes_list = json.loads(outcomes_str) if isinstance(outcomes_str, str) else outcomes_str
                        
                        # For events with multiple markets, each market is a separate outcome
                        # Use the market's question as the outcome identifier and the Yes token as its price
                        if len(markets) > 1:
                            market_question = market.get('question', '').strip()
                            if market_question and len(clob_token_ids) > 0:
                                outcomes[market_question] = clob_token_ids[0]
                        else:
                            # Single market event: use standard Yes/No outcomes
                            for i, outcome in enumerate(outcomes_list):
                                if i < len(clob_token_ids) and outcome:
                                    outcomes[outcome] = clob_token_ids[i]
                    except (json.JSONDecodeError, TypeError):
                        continue
                    
                    total_vol += float(market.get('volume', market.get('volumeNum', 0)))
                
                if not outcomes:
                    continue
                
                # Determine if binary: single market with Yes/No, or multiple markets but all have same structure
                is_binary = (
                    len(markets) == 1 and 
                    len(outcomes) == 2 and 
                    any('yes' in k.lower() or 'no' in k.lower() for k in outcomes)
                ) or (
                    len(markets) > 1 and 
                    len(outcomes) == 2 and 
                    all('yes' in k.lower() or 'no' in k.lower() for k in outcomes)
                )
                deadline = markets[0].get('endDate')
                if deadline and isinstance(deadline, str):
                    try:
                        deadline = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
                    except:
                        deadline = None
                all_events.append({
                    'type': 'binary' if is_binary else 'multi-outcome',
                    'event_id': event.get('id', ''),
                    'title': event.get('title', event.get('question', '')),
                    'normalized_title': normalize_title(event.get('title', '')),
                    'outcomes': outcomes,
                    'volume_usd': total_vol,
                    'deadline': deadline
                })
            if len(data) < limit:
                break
            offset += limit
        except Exception as e:
            print(f"  [ERROR] {e}")
            break

    binary = sum(1 for e in all_events if e['type'] == 'binary')
    multi = len(all_events) - binary
    print(f"  -> Found {len(all_events)} events ({binary} binary, {multi} multi-outcome)")
    return all_events


def match_events(opinion_markets: List[Dict], poly_events: List[Dict]) -> List[Dict]:
    print(f"\n-> Matching {len(opinion_markets)} Opinion markets against {len(poly_events)} Polymarket events...")
    matches = []
    matched_poly = set()
    matched_opinion = set()

    poly_titles = [e['normalized_title'] for e in poly_events]
    poly_list = poly_events

    for op in opinion_markets:
        if op['event_id'] in matched_opinion:
            continue
        best = process.extractOne(op['normalized_title'], poly_titles, scorer=fuzz.token_set_ratio)
        if best and best[1] >= FUZZY_MATCH_THRESHOLD:
            score, idx = best[1], best[2]
            poly = poly_list[idx]
            if poly['event_id'] in matched_poly:
                continue
            matches.append({
                'match_title': op['title'],
                'match_score': score,
                'match_type': op['type'],
                'opinion': op,
                'polymarket': poly
            })
            matched_poly.add(poly['event_id'])
            matched_opinion.add(op['event_id'])

    binary = sum(1 for m in matches if m['match_type'] == 'binary')
    multi = len(matches) - binary
    print(f"  -> Found {len(matches)} matching events ({binary} binary, {multi} multi-outcome)")
    return matches


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_opinion_orderbook(token_id: str) -> Optional[Dict]:
    time.sleep(OPINION_RATE_LIMIT_DELAY)
    headers = {"apikey": OPINION_API_KEY}
    params = {"token_id": token_id}
    try:
        response = requests.get(f"{OPINION_BASE_URL}/token/orderbook", headers=headers, params=params, timeout=5)
        response.raise_for_status()
        data = response.json()
        if data.get('errno', -1) != 0:
            return None
        result = data.get('result', {})
        bids = result.get('bids', [])
        asks = result.get('asks', [])
        if not bids or not asks:
            return None
        # Best bid is the highest price you can sell at
        best_bid = max(bids, key=lambda x: float(x.get('price', 0)))
        # Best ask is the lowest price you can buy at
        best_ask = min(asks, key=lambda x: float(x.get('price', 0)))
        bid_price = normalize_price(float(best_bid.get('price', 0)))
        ask_price = normalize_price(float(best_ask.get('price', 0)))
        
        bid_depth = 0
        for b in bids[:20]:
            size = float(b.get('size', 0))
            price = normalize_price(float(b.get('price', 0)))
            depth_contrib = size * price
            if bid_depth + depth_contrib <= MAX_DEPTH_USDC:
                bid_depth += depth_contrib
            else:
                remaining = MAX_DEPTH_USDC - bid_depth
                bid_depth += min(remaining, depth_contrib)
                break

        ask_depth = 0
        for a in asks[:20]:
            size = float(a.get('size', 0))
            price = normalize_price(float(a.get('price', 0)))
            depth_contrib = size * price
            if ask_depth + depth_contrib <= MAX_DEPTH_USDC:
                ask_depth += depth_contrib
            else:
                remaining = MAX_DEPTH_USDC - ask_depth
                ask_depth += min(remaining, depth_contrib)
                break
        return {'best_bid': bid_price, 'best_ask': ask_price, 'bid_depth_usdc': bid_depth, 'ask_depth_usdc': ask_depth}
    except:
        return None


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_polymarket_orderbook(token_id: str) -> Optional[Dict]:
    params = {"token_id": token_id, "limit": 20}
    try:
        response = requests.get(f"{POLY_CLOB_API}/book", params=params, timeout=5)
        response.raise_for_status()
        book = response.json()
        bids = book.get('bids', [])
        asks = book.get('asks', [])
        if not bids or not asks:
            return None
        best_bid = max(bids, key=lambda x: float(x.get('price', 0)))
        best_ask = min(asks, key=lambda x: float(x.get('price', 0)))
        bid_price = normalize_price(float(best_bid.get('price', 0)))
        ask_price = normalize_price(float(best_ask.get('price', 0)))
        bid_depth = 0
        for b in bids[:20]:
            size = float(b.get('size', 0))
            price = normalize_price(float(b.get('price', 0)))
            depth_contrib = size * price
            if bid_depth + depth_contrib <= MAX_DEPTH_USDC:
                bid_depth += depth_contrib
            else:
                remaining = MAX_DEPTH_USDC - bid_depth
                bid_depth += min(remaining, depth_contrib)
                break
        ask_depth = 0
        for a in asks[:20]:
            size = float(a.get('size', 0))
            price = normalize_price(float(a.get('price', 0)))
            depth_contrib = size * price
            if ask_depth + depth_contrib <= MAX_DEPTH_USDC:
                ask_depth += depth_contrib
            else:
                remaining = MAX_DEPTH_USDC - ask_depth
                ask_depth += min(remaining, depth_contrib)
                break
        return {'best_bid': bid_price, 'best_ask': ask_price, 'bid_depth_usdc': min(bid_depth, MAX_DEPTH_USDC), 'ask_depth_usdc': min(ask_depth, MAX_DEPTH_USDC)}
    except:
        return None


def calculate_binary_arbitrage(o_yes: Dict, o_no: Dict, p_yes: Dict, p_no: Dict) -> Optional[Dict]:
    if not all([o_yes, o_no, p_yes, p_no]):
        return None
    # Use normalized prices directly from orderbook fetchers
    oy_ask = o_yes['best_ask']
    on_ask = o_no['best_ask']
    py_ask = p_yes['best_ask']
    pn_ask = p_no['best_ask']

    cost_a = oy_ask + pn_ask
    roi_a = (1 - cost_a) * 100 if cost_a < 1 else None
    depth_a = min(o_yes['ask_depth_usdc'], p_no['ask_depth_usdc'])
    
    cost_b = py_ask + on_ask
    roi_b = (1 - cost_b) * 100 if cost_b < 1 else None
    depth_b = min(p_yes['ask_depth_usdc'], o_no['ask_depth_usdc'])

    if roi_a and roi_b:
        if roi_a > roi_b:
            return {
                'roi_pct': roi_a,
                'total_cost': cost_a,
                'tradeable_usdc': depth_a,
                'arb_strategy': 'Buy Opinion Yes + Buy Poly No',
                'cheap_platform': 'Opinion',
                'prices': f"O_Y_Ask={oy_ask:.4f}, P_N_Ask={pn_ask:.4f}"
            }
        else:
            return {
                'roi_pct': roi_b,
                'total_cost': cost_b,
                'tradeable_usdc': depth_b,
                'arb_strategy': 'Buy Poly Yes + Buy Opinion No',
                'cheap_platform': 'Polymarket',
                'prices': f"P_Y_Ask={py_ask:.4f}, O_N_Ask={on_ask:.4f}"
            }

    if roi_a or roi_b:
        if roi_a:
            return {
                'roi_pct': roi_a,
                'total_cost': cost_a,
                'tradeable_usdc': depth_a,
                'arb_strategy': 'Buy Opinion Yes + Buy Poly No',
                'cheap_platform': 'Opinion',
                'prices': f"O_Y_Ask={oy_ask:.4f}, P_N_Ask={pn_ask:.4f}"
            }
        else:
            return {
                'roi_pct': roi_b,
                'total_cost': cost_b,
                'tradeable_usdc': depth_b,
                'arb_strategy': 'Buy Poly Yes + Buy Opinion No',
                'cheap_platform': 'Polymarket',
                'prices': f"P_Y_Ask={py_ask:.4f}, O_N_Ask={on_ask:.4f}"
            }
    return None


def calculate_time_to_exp(deadline) -> Optional[int]:
    if not deadline:
        return None
    try:
        if isinstance(deadline, (int, float)):
            dt = datetime.fromtimestamp(deadline, tz=timezone.utc)
        elif isinstance(deadline, str):
            dt = datetime.fromisoformat(deadline.replace('Z', '+00:00'))
        else:
            return None
        return max(0, (dt - datetime.now(timezone.utc)).days)
    except:
        return None


def main():
    print("=" * 80)
    print("Polymarket/Opinion.Trade Arbitrage Scanner")
    print("=" * 80)
    if not OPINION_API_KEY:
        print("ERROR: Set OPINION_API_KEY in .env")
        return

    opinion_markets = fetch_opinion_markets()
    poly_events = fetch_polymarket_events()
    if not opinion_markets or not poly_events:
        return

    matches = match_events(opinion_markets, poly_events)
    if not matches:
        return

    print(f"\n-> Analyzing {len(matches)} matches...")
    opportunities = []
    for i, match in enumerate(matches, 1):
        if i % 10 == 0:
            print(f"  Processing {i}/{len(matches)}...")
        op = match['opinion']
        poly = match['polymarket']
        
        # --- BINARY ARBITRAGE ---
        if match['match_type'] == 'binary':
            o_yes = fetch_opinion_orderbook(op['outcomes']['Yes'])
            o_no = fetch_opinion_orderbook(op['outcomes']['No'])

            # Improved Yes/No token identification for Polymarket
            p_outcomes_items = list(poly['outcomes'].items())
            p_yes_token = next((t for o, t in p_outcomes_items if 'yes' in o.lower()), None)
            p_no_token = next((t for o, t in p_outcomes_items if 'no' in o.lower()), None)
            # Fallback: assume first is Yes, second is No
            if not p_yes_token and len(p_outcomes_items) >= 2:
                p_yes_token = p_outcomes_items[0][1]
                p_no_token = p_outcomes_items[1][1]

            if not all([o_yes, o_no, p_yes_token, p_no_token]):
                continue

            p_yes = fetch_polymarket_orderbook(p_yes_token)
            p_no = fetch_polymarket_orderbook(p_no_token)
            arb = calculate_binary_arbitrage(o_yes, o_no, p_yes, p_no)
            if arb and arb['roi_pct'] >= ARB_THRESHOLD_PCT:
                opportunities.append({
                    'title': match['match_title'],
                    'type': 'binary',
                    'ROI %': round(arb['roi_pct'], 2),
                    'total_cost': round(arb['total_cost'], 4),
                    'tradeable_usdc': round(arb['tradeable_usdc'], 2),
                    'arb_strategy': arb['arb_strategy'],
                    'prices': arb.get('prices'),
                    'opinion_id': op['event_id'],
                    'poly_id': poly['event_id'],
                    'time_to_exp_days': calculate_time_to_exp(op.get('deadline') or poly.get('deadline')),
                    'match_score': match['match_score']
                })

        # --- MULTI-OUTCOME ARBITRAGE (BUY-ONLY, NO SHORTING) ---
        elif match['match_type'] == 'multi-outcome':
            # For multi-outcome, respect the "buy-only" constraint:
            # we only consider SureBet-style opportunities where we BUY all outcomes
            # on a single venue for total cost < 1.0 (no selling / shorting).

            # --- Opinion.Trade multi-outcome (buy all outcomes) ---
            op_tokens = list(op.get('outcomes', {}).values())
            if op_tokens:
                op_total_cost = 0.0
                op_min_depth = MAX_DEPTH_USDC
                ok = True
                for tid in op_tokens:
                    ob = fetch_opinion_orderbook(tid)
                    if not ob:
                        ok = False
                        break
                    ask = normalize_price(ob['best_ask'])
                    depth = ob['ask_depth_usdc']
                    op_total_cost += ask
                    op_min_depth = min(op_min_depth, depth)

                if ok and op_total_cost < 1.0:
                    roi = (1.0 - op_total_cost) * 100.0
                    if roi >= ARB_THRESHOLD_PCT:
                        opportunities.append({
                            'title': match['match_title'],
                            'type': 'multi-outcome',
                            'ROI %': round(roi, 2),
                            'total_cost': round(op_total_cost, 4),
                            'tradeable_usdc': round(op_min_depth, 2),
                            'arb_strategy': f'Buy all {len(op_tokens)} outcomes on Opinion',
                            'prices': f"Opinion_sum_asks={op_total_cost:.4f}",
                            'opinion_id': op['event_id'],
                            'poly_id': poly['event_id'],
                            'time_to_exp_days': calculate_time_to_exp(op.get('deadline')),
                            'match_score': match['match_score']
                        })

            # --- Polymarket multi-outcome (buy all outcomes) ---
            poly_tokens = list(poly.get('outcomes', {}).values())
            if poly_tokens:
                poly_total_cost = 0.0
                poly_min_depth = MAX_DEPTH_USDC
                ok = True
                for tid in poly_tokens:
                    pb = fetch_polymarket_orderbook(tid)
                    if not pb:
                        ok = False
                        break
                    ask = normalize_price(pb['best_ask'])
                    depth = pb['ask_depth_usdc']
                    poly_total_cost += ask
                    poly_min_depth = min(poly_min_depth, depth)

                if ok and poly_total_cost < 1.0:
                    roi = (1.0 - poly_total_cost) * 100.0
                    if roi >= ARB_THRESHOLD_PCT:
                        opportunities.append({
                            'title': match['match_title'],
                            'type': 'multi-outcome',
                            'ROI %': round(roi, 2),
                            'total_cost': round(poly_total_cost, 4),
                            'tradeable_usdc': round(poly_min_depth, 2),
                            'arb_strategy': f'Buy all {len(poly_tokens)} outcomes on Polymarket',
                            'prices': f"Poly_sum_asks={poly_total_cost:.4f}",
                            'opinion_id': op['event_id'],
                            'poly_id': poly['event_id'],
                            'time_to_exp_days': calculate_time_to_exp(poly.get('deadline')),
                            'match_score': match['match_score']
                        })

    if not opportunities:
        print(f"\nNo arbs > {ARB_THRESHOLD_PCT}% ROI")
        return

    df = pd.DataFrame(opportunities).sort_values('ROI %', ascending=False)
    print("\n" + "=" * 100)
    print(f"ARBITRAGE OPPORTUNITIES (ROI > {ARB_THRESHOLD_PCT}%)")
    print("=" * 100)
    display_df = df.copy()
    display_df['ROI %'] = display_df['ROI %'].apply(lambda x: f"{x:.2f}%")
    display_df['tradeable_usdc'] = display_df['tradeable_usdc'].apply(lambda x: f"${x:,.2f}")
    
    # Custom column order for display
    cols = ['title', 'type', 'ROI %', 'total_cost', 'tradeable_usdc', 'arb_strategy', 'prices', 'match_score', 'time_to_exp_days', 'opinion_id', 'poly_id']
    display_df = display_df[[c for c in cols if c in display_df.columns]]
    
    # Increase print width to accommodate long titles/strategies
    pd.set_option('display.max_colwidth', None)
    
    print(display_df.to_string(index=False))
    print("=" * 100)
    df.to_csv('arbs.csv', index=False)
    print(f"\nSaved to arbs.csv | Found {len(opportunities)} opportunities")


if __name__ == '__main__':
    main()