"""
Live Arbitrage Dashboard - Auto-refreshing web dashboard
Runs a Flask server that updates data every 30 seconds (configurable)
"""

import os
import sys
import threading
import time
from datetime import datetime
from flask import Flask, jsonify, render_template_string, request

# Import the scanner functions
from arbitrage_scanner import (
    fetch_opinion_markets,
    fetch_polymarket_events,
    match_events,
    fetch_opinion_orderbook,
    fetch_polymarket_orderbook,
    calculate_binary_arbitrage,
    calculate_time_to_exp,
    are_outcomes_mutually_exclusive,
    calculate_opinion_fee,
    MAX_DEPTH_USDC,
    OPINION_API_KEY,
)

app = Flask(__name__)

# Global state
latest_data = {
    "opportunities": [],
    "last_updated": None,
    "scan_in_progress": False,
    "stats": {
        "opinion_markets": 0,
        "poly_events": 0,
        "matches": 0,
    },
    "settings": {
        "refresh_interval": 30,
        "roi_threshold": 1.0,
    }
}
data_lock = threading.Lock()
stop_scanner = threading.Event()


def run_scan(roi_threshold=1.0):
    """Run a full arbitrage scan and update global state."""
    global latest_data

    with data_lock:
        if latest_data["scan_in_progress"]:
            return
        latest_data["scan_in_progress"] = True

    try:
        print(f"[{datetime.now().strftime('%H:%M:%S')}] Starting scan (ROI threshold: {roi_threshold}%)...")

        opinion_markets = fetch_opinion_markets()
        poly_events = fetch_polymarket_events()

        if not opinion_markets or not poly_events:
            with data_lock:
                latest_data["scan_in_progress"] = False
            return

        matches = match_events(opinion_markets, poly_events)

        opportunities = []
        for match in matches:
            op = match['opinion']
            poly = match['polymarket']

            # Binary check
            op_has_binary = op['type'] == 'binary' and 'Yes' in op.get('outcomes', {}) and 'No' in op.get('outcomes', {})
            p_outcomes_items = list(poly.get('outcomes', {}).items())
            p_yes_token = next((t for o, t in p_outcomes_items if 'yes' in o.lower()), None)
            p_no_token = next((t for o, t in p_outcomes_items if 'no' in o.lower()), None)
            if (not p_yes_token or not p_no_token) and len(p_outcomes_items) == 2:
                p_yes_token = p_outcomes_items[0][1]
                p_no_token = p_outcomes_items[1][1]
            poly_has_binary = p_yes_token is not None and p_no_token is not None

            # Binary arbitrage
            if op_has_binary and poly_has_binary:
                o_yes = fetch_opinion_orderbook(op['outcomes']['Yes'])
                o_no = fetch_opinion_orderbook(op['outcomes']['No'])
                if not all([o_yes, o_no, p_yes_token, p_no_token]):
                    continue
                p_yes = fetch_polymarket_orderbook(p_yes_token)
                p_no = fetch_polymarket_orderbook(p_no_token)
                arb = calculate_binary_arbitrage(o_yes, o_no, p_yes, p_no)
                if arb and arb['roi_pct'] >= roi_threshold:
                    opportunities.append({
                        'title': match['match_title'],
                        'type': 'binary',
                        'roi': round(arb['roi_pct'], 2),
                        'total_cost': round(arb['total_cost'], 4),
                        'tradeable_usdc': round(arb['tradeable_usdc'], 2),
                        'strategy': arb['arb_strategy'],
                        'prices': arb.get('prices'),
                        'opinion_id': op['event_id'],
                        'poly_id': poly['event_id'],
                        'expiry_days': calculate_time_to_exp(op.get('deadline') or poly.get('deadline')),
                        'match_score': match['match_score']
                    })
            else:
                # Multi-outcome - check exclusivity
                op_outcomes = op.get('outcomes', {})
                poly_outcomes = poly.get('outcomes', {})
                op_outcome_names = list(op_outcomes.keys())
                poly_outcome_names = list(poly_outcomes.keys())

                op_exclusive, _ = are_outcomes_mutually_exclusive(op_outcome_names)
                poly_exclusive, _ = are_outcomes_mutually_exclusive(poly_outcome_names)

                if not op_exclusive and not poly_exclusive:
                    continue

                # Fetch orderbooks
                op_orderbooks = {}
                for name, tid in op_outcomes.items():
                    ob = fetch_opinion_orderbook(tid)
                    if ob:
                        op_orderbooks[name] = ob

                poly_orderbooks = {}
                for name, tid in poly_outcomes.items():
                    ob = fetch_polymarket_orderbook(tid)
                    if ob:
                        poly_orderbooks[name] = ob

                # Strategy 1: Buy all on Opinion
                if op_exclusive and len(op_orderbooks) >= 2 and len(op_orderbooks) == len(op_outcomes):
                    total_cost = sum(ob['best_ask'] for ob in op_orderbooks.values())
                    total_fee = sum(calculate_opinion_fee(ob['best_ask'], ob['ask_depth_usdc'] * ob['best_ask']) for ob in op_orderbooks.values())
                    cost_with_fees = total_cost + total_fee
                    if cost_with_fees < 1.0:
                        roi = (1.0 - cost_with_fees) * 100.0
                        if roi >= roi_threshold:
                            opportunities.append({
                                'title': match['match_title'],
                                'type': 'multi-outcome',
                                'roi': round(roi, 2),
                                'total_cost': round(cost_with_fees, 4),
                                'tradeable_usdc': round(min(ob['ask_depth_usdc'] for ob in op_orderbooks.values()), 2),
                                'strategy': f'Buy all {len(op_orderbooks)} outcomes on Opinion',
                                'prices': f"sum={total_cost:.4f}, fees={total_fee:.4f}",
                                'opinion_id': op['event_id'],
                                'poly_id': poly['event_id'],
                                'expiry_days': calculate_time_to_exp(op.get('deadline')),
                                'match_score': match['match_score']
                            })

                # Strategy 2: Buy all on Polymarket
                if poly_exclusive and len(poly_orderbooks) >= 2 and len(poly_orderbooks) == len(poly_outcomes):
                    total_cost = sum(ob['best_ask'] for ob in poly_orderbooks.values())
                    if total_cost < 1.0:
                        roi = (1.0 - total_cost) * 100.0
                        if roi >= roi_threshold:
                            opportunities.append({
                                'title': match['match_title'],
                                'type': 'multi-outcome',
                                'roi': round(roi, 2),
                                'total_cost': round(total_cost, 4),
                                'tradeable_usdc': round(min(ob['ask_depth_usdc'] for ob in poly_orderbooks.values()), 2),
                                'strategy': f'Buy all {len(poly_orderbooks)} outcomes on Polymarket',
                                'prices': f"sum={total_cost:.4f}",
                                'opinion_id': op['event_id'],
                                'poly_id': poly['event_id'],
                                'expiry_days': calculate_time_to_exp(poly.get('deadline')),
                                'match_score': match['match_score']
                            })

        # Sort by ROI
        opportunities.sort(key=lambda x: x['roi'], reverse=True)

        with data_lock:
            latest_data["opportunities"] = opportunities
            latest_data["last_updated"] = datetime.now().isoformat()
            latest_data["stats"] = {
                "opinion_markets": len(opinion_markets),
                "poly_events": len(poly_events),
                "matches": len(matches),
            }
            latest_data["scan_in_progress"] = False

        print(f"[{datetime.now().strftime('%H:%M:%S')}] Scan complete. Found {len(opportunities)} opportunities.")

    except Exception as e:
        print(f"Scan error: {e}")
        import traceback
        traceback.print_exc()
        with data_lock:
            latest_data["scan_in_progress"] = False


def background_scanner():
    """Background thread that runs scans at the configured interval."""
    # Sleep first since initial scan already ran
    with data_lock:
        interval = latest_data["settings"]["refresh_interval"]

    for _ in range(interval):
        if stop_scanner.is_set():
            return
        time.sleep(1)

    while not stop_scanner.is_set():
        with data_lock:
            interval = latest_data["settings"]["refresh_interval"]
            roi = latest_data["settings"]["roi_threshold"]

        run_scan(roi_threshold=roi)

        # Sleep in small increments to allow quick shutdown
        for _ in range(interval):
            if stop_scanner.is_set():
                break
            time.sleep(1)


@app.route('/api/data')
def get_data():
    """API endpoint to get latest arbitrage data."""
    with data_lock:
        return jsonify(latest_data)


@app.route('/api/settings', methods=['POST'])
def update_settings():
    """API endpoint to update settings."""
    data = request.get_json()
    with data_lock:
        if 'refresh_interval' in data:
            latest_data["settings"]["refresh_interval"] = max(10, min(300, int(data['refresh_interval'])))
        if 'roi_threshold' in data:
            latest_data["settings"]["roi_threshold"] = max(0.1, min(50, float(data['roi_threshold'])))
        return jsonify(latest_data["settings"])


@app.route('/api/refresh', methods=['POST'])
def force_refresh():
    """Force an immediate refresh."""
    with data_lock:
        roi = latest_data["settings"]["roi_threshold"]
    threading.Thread(target=run_scan, args=(roi,), daemon=True).start()
    return jsonify({"status": "refresh started"})


@app.route('/')
def dashboard():
    """Serve the live dashboard."""
    return render_template_string(DASHBOARD_HTML)


DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Live Arbitrage Dashboard</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            min-height: 100vh;
            color: #e4e4e4;
        }
        .container { max-width: 1400px; margin: 0 auto; padding: 20px; }
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 20px 0;
            border-bottom: 1px solid rgba(255,255,255,0.1);
            margin-bottom: 20px;
            flex-wrap: wrap;
            gap: 15px;
        }
        h1 {
            font-size: 1.6rem;
            background: linear-gradient(90deg, #00d4ff, #7b2cbf);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .header-controls {
            display: flex;
            align-items: center;
            gap: 15px;
            flex-wrap: wrap;
        }
        .control-group {
            display: flex;
            align-items: center;
            gap: 8px;
            background: rgba(255,255,255,0.05);
            padding: 8px 12px;
            border-radius: 8px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .control-group label {
            font-size: 0.8rem;
            color: #888;
        }
        .control-group input {
            width: 60px;
            padding: 6px 8px;
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 4px;
            background: rgba(0,0,0,0.3);
            color: #fff;
            font-size: 0.85rem;
            text-align: center;
        }
        .control-group input:focus {
            outline: none;
            border-color: #00d4ff;
        }
        .control-group span {
            font-size: 0.8rem;
            color: #666;
        }
        .status-panel {
            display: flex;
            align-items: center;
            gap: 15px;
            background: rgba(255,255,255,0.05);
            padding: 10px 15px;
            border-radius: 8px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .status-indicator {
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .status-dot {
            width: 10px;
            height: 10px;
            border-radius: 50%;
            background: #00ff88;
        }
        .status-dot.scanning {
            background: #ffcc00;
            animation: pulse 1s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.5; transform: scale(1.2); }
        }
        .last-updated {
            font-size: 0.85rem;
            color: #888;
        }
        .last-updated span {
            color: #00d4ff;
            font-weight: 600;
            font-size: 1.1rem;
        }
        .refresh-btn {
            padding: 8px 15px;
            background: linear-gradient(135deg, #00d4ff, #0099cc);
            border: none;
            border-radius: 6px;
            color: #fff;
            font-size: 0.85rem;
            font-weight: 600;
            cursor: pointer;
            transition: opacity 0.2s;
        }
        .refresh-btn:hover { opacity: 0.8; }
        .refresh-btn:disabled { opacity: 0.5; cursor: not-allowed; }
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 12px;
            margin-bottom: 20px;
        }
        .stat-card {
            background: rgba(255,255,255,0.05);
            border-radius: 10px;
            padding: 15px;
            text-align: center;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .stat-value { font-size: 1.6rem; font-weight: 700; color: #00d4ff; }
        .stat-label { font-size: 0.75rem; color: #888; margin-top: 4px; }
        .opps-grid {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
            gap: 18px;
        }
        .opp-card {
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 18px;
            border: 1px solid rgba(255,255,255,0.1);
            transition: transform 0.2s, box-shadow 0.2s;
        }
        .opp-card:hover {
            transform: translateY(-3px);
            box-shadow: 0 15px 40px rgba(0,0,0,0.4);
            border-color: rgba(0,212,255,0.3);
        }
        .opp-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 10px;
        }
        .opp-type {
            font-size: 0.65rem;
            padding: 4px 10px;
            border-radius: 20px;
            font-weight: 600;
            text-transform: uppercase;
        }
        .type-binary { background: rgba(0,212,255,0.2); color: #00d4ff; }
        .type-multi { background: rgba(123,44,191,0.2); color: #b56cff; }
        .opp-roi { font-size: 1.4rem; font-weight: 700; }
        .roi-high { color: #00ff88; }
        .roi-medium { color: #ffcc00; }
        .roi-low { color: #ff6b6b; }
        .opp-title {
            font-size: 0.95rem;
            font-weight: 600;
            margin-bottom: 12px;
            color: #fff;
            line-height: 1.4;
        }
        .opp-details { margin-bottom: 10px; }
        .detail-row {
            display: flex;
            justify-content: space-between;
            padding: 5px 0;
            border-bottom: 1px solid rgba(255,255,255,0.05);
        }
        .detail-label { color: #888; font-size: 0.8rem; }
        .detail-value { color: #e4e4e4; font-size: 0.8rem; font-weight: 500; }
        .opp-prices {
            font-size: 0.7rem;
            color: #666;
            padding: 8px;
            background: rgba(0,0,0,0.2);
            border-radius: 6px;
            margin-bottom: 10px;
            font-family: monospace;
            word-break: break-all;
        }
        .opp-links { display: flex; gap: 8px; }
        .link-btn {
            flex: 1;
            padding: 9px;
            border-radius: 6px;
            text-decoration: none;
            text-align: center;
            font-size: 0.8rem;
            font-weight: 600;
            transition: opacity 0.2s;
        }
        .link-btn:hover { opacity: 0.8; }
        .link-btn.opinion { background: linear-gradient(135deg, #7b2cbf, #5a189a); color: #fff; }
        .link-btn.poly { background: linear-gradient(135deg, #00d4ff, #0099cc); color: #fff; }
        .no-opps {
            text-align: center;
            padding: 50px 20px;
            color: #666;
            grid-column: 1 / -1;
        }
        .no-opps-icon { font-size: 2.5rem; margin-bottom: 12px; }
        .no-opps-text { font-size: 1rem; }
        footer {
            text-align: center;
            padding: 15px;
            color: #444;
            font-size: 0.75rem;
            margin-top: 25px;
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>Live Arbitrage Dashboard</h1>
            <div class="header-controls">
                <div class="control-group">
                    <label>Refresh</label>
                    <input type="number" id="refreshInterval" value="30" min="10" max="300">
                    <span>sec</span>
                </div>
                <div class="control-group">
                    <label>Min ROI</label>
                    <input type="number" id="roiThreshold" value="1.0" min="0.1" max="50" step="0.1">
                    <span>%</span>
                </div>
                <div class="status-panel">
                    <div class="status-indicator">
                        <div class="status-dot" id="statusDot"></div>
                        <span id="statusText">Ready</span>
                    </div>
                    <div class="last-updated">
                        <span id="secondsAgo">--</span>s ago
                    </div>
                    <button class="refresh-btn" id="refreshBtn" onclick="forceRefresh()">Refresh Now</button>
                </div>
            </div>
        </header>

        <div class="stats-grid">
            <div class="stat-card">
                <div class="stat-value" id="oppCount">--</div>
                <div class="stat-label">Opportunities</div>
            </div>
            <div class="stat-card">
                <div class="stat-value" id="bestRoi">--%</div>
                <div class="stat-label">Best ROI</div>
            </div>
            <div class="stat-card">
                <div class="stat-value" id="opinionMarkets">--</div>
                <div class="stat-label">Opinion Markets</div>
            </div>
            <div class="stat-card">
                <div class="stat-value" id="polyEvents">--</div>
                <div class="stat-label">Poly Events</div>
            </div>
            <div class="stat-card">
                <div class="stat-value" id="matchCount">--</div>
                <div class="stat-label">Matched</div>
            </div>
        </div>

        <div id="oppsContainer" class="opps-grid"></div>

        <footer>
            Auto-refreshes based on interval setting
        </footer>
    </div>

    <script>
        let lastUpdatedTime = null;
        let currentSettings = { refresh_interval: 30, roi_threshold: 1.0 };

        // Debounce for settings changes
        let settingsTimeout = null;

        document.getElementById('refreshInterval').addEventListener('change', function() {
            clearTimeout(settingsTimeout);
            settingsTimeout = setTimeout(() => updateSettings(), 500);
        });

        document.getElementById('roiThreshold').addEventListener('change', function() {
            clearTimeout(settingsTimeout);
            settingsTimeout = setTimeout(() => {
                updateSettings();
                forceRefresh();
            }, 500);
        });

        async function updateSettings() {
            const interval = parseInt(document.getElementById('refreshInterval').value) || 30;
            const roi = parseFloat(document.getElementById('roiThreshold').value) || 1.0;

            try {
                const response = await fetch('/api/settings', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ refresh_interval: interval, roi_threshold: roi })
                });
                const data = await response.json();
                currentSettings = data;
                document.getElementById('refreshInterval').value = data.refresh_interval;
                document.getElementById('roiThreshold').value = data.roi_threshold;
            } catch (error) {
                console.error('Failed to update settings:', error);
            }
        }

        async function forceRefresh() {
            const btn = document.getElementById('refreshBtn');
            btn.disabled = true;
            btn.textContent = 'Refreshing...';

            try {
                await fetch('/api/refresh', { method: 'POST' });
            } catch (error) {
                console.error('Failed to refresh:', error);
            }

            setTimeout(() => {
                btn.disabled = false;
                btn.textContent = 'Refresh Now';
            }, 2000);
        }

        function updateSecondsAgo() {
            if (lastUpdatedTime) {
                const seconds = Math.floor((Date.now() - lastUpdatedTime) / 1000);
                document.getElementById('secondsAgo').textContent = seconds;
            }
        }

        function getRoiClass(roi) {
            if (roi >= 5) return 'roi-high';
            if (roi >= 2) return 'roi-medium';
            return 'roi-low';
        }

        function renderOpportunities(opportunities) {
            const container = document.getElementById('oppsContainer');

            if (!opportunities || opportunities.length === 0) {
                container.innerHTML = `
                    <div class="no-opps">
                        <div class="no-opps-icon">📊</div>
                        <div class="no-opps-text">No arbitrage opportunities above ${currentSettings.roi_threshold}% ROI threshold</div>
                    </div>
                `;
                return;
            }

            container.innerHTML = opportunities.map(opp => `
                <div class="opp-card">
                    <div class="opp-header">
                        <span class="opp-type ${opp.type === 'binary' ? 'type-binary' : 'type-multi'}">${opp.type}</span>
                        <span class="opp-roi ${getRoiClass(opp.roi)}">${opp.roi.toFixed(2)}%</span>
                    </div>
                    <div class="opp-title">${opp.title.length > 55 ? opp.title.substring(0, 55) + '...' : opp.title}</div>
                    <div class="opp-details">
                        <div class="detail-row">
                            <span class="detail-label">Strategy</span>
                            <span class="detail-value">${opp.strategy}</span>
                        </div>
                        <div class="detail-row">
                            <span class="detail-label">Total Cost</span>
                            <span class="detail-value">$${opp.total_cost.toFixed(4)}</span>
                        </div>
                        <div class="detail-row">
                            <span class="detail-label">Tradeable</span>
                            <span class="detail-value">$${opp.tradeable_usdc.toLocaleString()}</span>
                        </div>
                        <div class="detail-row">
                            <span class="detail-label">Expires</span>
                            <span class="detail-value">${opp.expiry_days ? opp.expiry_days + 'd' : 'N/A'}</span>
                        </div>
                    </div>
                    <div class="opp-prices">${opp.prices}</div>
                    <div class="opp-links">
                        <a href="https://opinion.trade/market/${opp.opinion_id}" target="_blank" class="link-btn opinion">Opinion</a>
                        <a href="https://polymarket.com/event/${opp.poly_id}" target="_blank" class="link-btn poly">Polymarket</a>
                    </div>
                </div>
            `).join('');
        }

        async function fetchData() {
            try {
                const response = await fetch('/api/data');
                const data = await response.json();

                // Update settings from server
                currentSettings = data.settings;
                document.getElementById('refreshInterval').value = data.settings.refresh_interval;
                document.getElementById('roiThreshold').value = data.settings.roi_threshold;

                // Update status
                const dot = document.getElementById('statusDot');
                const text = document.getElementById('statusText');
                if (data.scan_in_progress) {
                    dot.classList.add('scanning');
                    text.textContent = 'Scanning...';
                } else {
                    dot.classList.remove('scanning');
                    text.textContent = 'Live';
                }

                // Update stats
                document.getElementById('oppCount').textContent = data.opportunities.length;
                document.getElementById('bestRoi').textContent =
                    data.opportunities.length > 0
                        ? data.opportunities[0].roi.toFixed(1) + '%'
                        : '0%';
                document.getElementById('opinionMarkets').textContent = data.stats.opinion_markets || '--';
                document.getElementById('polyEvents').textContent = data.stats.poly_events || '--';
                document.getElementById('matchCount').textContent = data.stats.matches || '--';

                // Update last updated time
                if (data.last_updated) {
                    lastUpdatedTime = new Date(data.last_updated).getTime();
                }

                // Render opportunities
                renderOpportunities(data.opportunities);

            } catch (error) {
                console.error('Failed to fetch data:', error);
            }
        }

        // Initial fetch
        fetchData();

        // Poll every 2 seconds for UI updates
        setInterval(fetchData, 2000);

        // Update seconds counter every second
        setInterval(updateSecondsAgo, 1000);
    </script>
</body>
</html>
"""


def main():
    if not OPINION_API_KEY:
        print("ERROR: Set OPINION_API_KEY in .env")
        sys.exit(1)

    print("=" * 60)
    print("Live Arbitrage Dashboard")
    print("=" * 60)
    print("Running initial scan...")

    # Run initial scan BEFORE starting server
    run_scan(roi_threshold=latest_data["settings"]["roi_threshold"])

    print(f"\nStarting server at http://localhost:5050")
    print(f"Default refresh interval: 30 seconds")
    print("Press Ctrl+C to stop")
    print("=" * 60)

    # Start background scanner thread
    scanner_thread = threading.Thread(target=background_scanner, daemon=True)
    scanner_thread.start()

    # Run Flask
    app.run(host='0.0.0.0', port=5050, debug=False, threaded=True)


if __name__ == '__main__':
    main()
