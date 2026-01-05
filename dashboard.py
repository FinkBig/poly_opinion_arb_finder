"""
Arbitrage Dashboard - Visual display of detected opportunities
Generates an interactive HTML dashboard from arbs.csv
"""

import pandas as pd
import webbrowser
import os
from datetime import datetime
from pathlib import Path


def generate_empty_dashboard() -> str:
    """Generate an HTML dashboard showing no opportunities found."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Arbitrage Dashboard</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            min-height: 100vh;
            color: #e4e4e4;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .container {{
            text-align: center;
            padding: 40px;
        }}
        h1 {{
            font-size: 2.5rem;
            background: linear-gradient(90deg, #00d4ff, #7b2cbf);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 20px;
        }}
        .message {{
            font-size: 1.2rem;
            color: #888;
            margin-bottom: 30px;
        }}
        .icon {{
            font-size: 4rem;
            margin-bottom: 20px;
        }}
        .stats {{
            display: flex;
            gap: 30px;
            justify-content: center;
            margin-top: 30px;
        }}
        .stat {{
            background: rgba(255,255,255,0.05);
            padding: 20px 30px;
            border-radius: 12px;
            border: 1px solid rgba(255,255,255,0.1);
        }}
        .stat-value {{ font-size: 1.5rem; color: #00d4ff; }}
        .stat-label {{ font-size: 0.85rem; color: #666; margin-top: 5px; }}
        .timestamp {{ color: #444; font-size: 0.8rem; margin-top: 40px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="icon">📊</div>
        <h1>No Arbitrage Opportunities</h1>
        <p class="message">
            The scanner found no valid arbitrage opportunities above the ROI threshold.<br>
            This is expected - true arbitrage is rare and gets captured quickly.
        </p>
        <div class="stats">
            <div class="stat">
                <div class="stat-value">0</div>
                <div class="stat-label">Opportunities Found</div>
            </div>
            <div class="stat">
                <div class="stat-value">1.0%</div>
                <div class="stat-label">ROI Threshold</div>
            </div>
        </div>
        <p class="timestamp">Last scan: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    </div>
</body>
</html>"""


def generate_dashboard(csv_path: str = 'arbs.csv', output_path: str = 'dashboard.html'):
    """Generate an interactive HTML dashboard from arbitrage opportunities."""

    # Read the CSV
    if not os.path.exists(csv_path):
        print(f"Error: {csv_path} not found. Run arbitrage_scanner.py first.")
        return None

    try:
        df = pd.read_csv(csv_path)
    except pd.errors.EmptyDataError:
        df = pd.DataFrame()

    if df.empty:
        print("No opportunities found. Generating empty dashboard...")
        # Generate empty dashboard
        empty_html = generate_empty_dashboard()
        with open(output_path, 'w') as f:
            f.write(empty_html)
        print(f"Empty dashboard generated: {output_path}")
        return output_path

    # Calculate summary stats
    total_opps = len(df)
    avg_roi = df['ROI %'].mean()
    max_roi = df['ROI %'].max()
    total_tradeable = df['tradeable_usdc'].sum()

    # Group by type
    type_counts = df['type'].value_counts().to_dict()

    # Generate opportunity cards HTML
    cards_html = ""
    for idx, row in df.iterrows():
        roi = row['ROI %']
        roi_class = "roi-high" if roi >= 20 else "roi-medium" if roi >= 10 else "roi-low"

        # Truncate title for display
        title = row['title'][:60] + "..." if len(str(row['title'])) > 60 else row['title']

        exp_days = row.get('time_to_exp_days', 'N/A')
        exp_display = f"{int(exp_days)}d" if pd.notna(exp_days) else "N/A"

        cards_html += f"""
        <div class="opp-card">
            <div class="opp-header">
                <span class="opp-type type-{row['type'].replace('-', '')}">{row['type']}</span>
                <span class="opp-roi {roi_class}">{roi:.2f}%</span>
            </div>
            <div class="opp-title">{title}</div>
            <div class="opp-details">
                <div class="detail-row">
                    <span class="detail-label">Strategy</span>
                    <span class="detail-value">{row['arb_strategy']}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-label">Total Cost</span>
                    <span class="detail-value">${row['total_cost']:.4f}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-label">Tradeable</span>
                    <span class="detail-value">${row['tradeable_usdc']:,.2f}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-label">Expires</span>
                    <span class="detail-value">{exp_display}</span>
                </div>
                <div class="detail-row">
                    <span class="detail-label">Match Score</span>
                    <span class="detail-value">{row['match_score']:.0f}%</span>
                </div>
            </div>
            <div class="opp-prices">{row['prices']}</div>
            <div class="opp-links">
                <a href="https://opinion.trade/market/{row['opinion_id']}" target="_blank" class="link-btn opinion">Opinion</a>
                <a href="https://polymarket.com/event/{row['poly_id']}" target="_blank" class="link-btn poly">Polymarket</a>
            </div>
        </div>
        """

    # Generate chart data
    roi_data = df['ROI %'].tolist()
    labels = [row['title'][:25] + "..." if len(str(row['title'])) > 25 else row['title'] for _, row in df.iterrows()]

    # Type distribution for pie chart
    type_labels = list(type_counts.keys())
    type_values = list(type_counts.values())

    html_content = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Arbitrage Dashboard</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}

        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            min-height: 100vh;
            color: #e4e4e4;
        }}

        .container {{
            max-width: 1400px;
            margin: 0 auto;
            padding: 20px;
        }}

        header {{
            text-align: center;
            padding: 30px 0;
            border-bottom: 1px solid rgba(255,255,255,0.1);
            margin-bottom: 30px;
        }}

        h1 {{
            font-size: 2.5rem;
            background: linear-gradient(90deg, #00d4ff, #7b2cbf);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            margin-bottom: 10px;
        }}

        .subtitle {{
            color: #888;
            font-size: 0.9rem;
        }}

        .stats-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }}

        .stat-card {{
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 20px;
            text-align: center;
            border: 1px solid rgba(255,255,255,0.1);
            transition: transform 0.2s, box-shadow 0.2s;
        }}

        .stat-card:hover {{
            transform: translateY(-2px);
            box-shadow: 0 10px 30px rgba(0,0,0,0.3);
        }}

        .stat-value {{
            font-size: 2rem;
            font-weight: 700;
            color: #00d4ff;
        }}

        .stat-label {{
            font-size: 0.85rem;
            color: #888;
            margin-top: 5px;
        }}

        .charts-row {{
            display: grid;
            grid-template-columns: 2fr 1fr;
            gap: 20px;
            margin-bottom: 30px;
        }}

        @media (max-width: 900px) {{
            .charts-row {{
                grid-template-columns: 1fr;
            }}
        }}

        .chart-container {{
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 20px;
            border: 1px solid rgba(255,255,255,0.1);
        }}

        .chart-title {{
            font-size: 1.1rem;
            margin-bottom: 15px;
            color: #fff;
        }}

        .section-title {{
            font-size: 1.5rem;
            margin-bottom: 20px;
            color: #fff;
        }}

        .opps-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
            gap: 20px;
        }}

        .opp-card {{
            background: rgba(255,255,255,0.05);
            border-radius: 12px;
            padding: 20px;
            border: 1px solid rgba(255,255,255,0.1);
            transition: transform 0.2s, box-shadow 0.2s;
        }}

        .opp-card:hover {{
            transform: translateY(-3px);
            box-shadow: 0 15px 40px rgba(0,0,0,0.4);
            border-color: rgba(0,212,255,0.3);
        }}

        .opp-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        }}

        .opp-type {{
            font-size: 0.7rem;
            padding: 4px 10px;
            border-radius: 20px;
            font-weight: 600;
            text-transform: uppercase;
        }}

        .type-binary {{
            background: rgba(0,212,255,0.2);
            color: #00d4ff;
        }}

        .type-multioutcome {{
            background: rgba(123,44,191,0.2);
            color: #b56cff;
        }}

        .type-multioutcomecross {{
            background: rgba(255,165,0,0.2);
            color: #ffa500;
        }}

        .opp-roi {{
            font-size: 1.5rem;
            font-weight: 700;
        }}

        .roi-high {{
            color: #00ff88;
        }}

        .roi-medium {{
            color: #ffcc00;
        }}

        .roi-low {{
            color: #ff6b6b;
        }}

        .opp-title {{
            font-size: 1rem;
            font-weight: 600;
            margin-bottom: 15px;
            color: #fff;
            line-height: 1.4;
        }}

        .opp-details {{
            margin-bottom: 12px;
        }}

        .detail-row {{
            display: flex;
            justify-content: space-between;
            padding: 6px 0;
            border-bottom: 1px solid rgba(255,255,255,0.05);
        }}

        .detail-label {{
            color: #888;
            font-size: 0.85rem;
        }}

        .detail-value {{
            color: #e4e4e4;
            font-size: 0.85rem;
            font-weight: 500;
        }}

        .opp-prices {{
            font-size: 0.75rem;
            color: #666;
            padding: 10px;
            background: rgba(0,0,0,0.2);
            border-radius: 6px;
            margin-bottom: 12px;
            font-family: monospace;
            word-break: break-all;
        }}

        .opp-links {{
            display: flex;
            gap: 10px;
        }}

        .link-btn {{
            flex: 1;
            padding: 10px;
            border-radius: 6px;
            text-decoration: none;
            text-align: center;
            font-size: 0.85rem;
            font-weight: 600;
            transition: opacity 0.2s;
        }}

        .link-btn:hover {{
            opacity: 0.8;
        }}

        .link-btn.opinion {{
            background: linear-gradient(135deg, #7b2cbf, #5a189a);
            color: #fff;
        }}

        .link-btn.poly {{
            background: linear-gradient(135deg, #00d4ff, #0099cc);
            color: #fff;
        }}

        footer {{
            text-align: center;
            padding: 30px;
            color: #666;
            font-size: 0.85rem;
            margin-top: 40px;
            border-top: 1px solid rgba(255,255,255,0.1);
        }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>Arbitrage Dashboard</h1>
            <p class="subtitle">Polymarket / Opinion.Trade Opportunities • Generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
        </header>

        <div class="stats-grid">
            <div class="stat-card">
                <div class="stat-value">{total_opps}</div>
                <div class="stat-label">Total Opportunities</div>
            </div>
            <div class="stat-card">
                <div class="stat-value">{avg_roi:.1f}%</div>
                <div class="stat-label">Average ROI</div>
            </div>
            <div class="stat-card">
                <div class="stat-value">{max_roi:.1f}%</div>
                <div class="stat-label">Best ROI</div>
            </div>
            <div class="stat-card">
                <div class="stat-value">${total_tradeable:,.0f}</div>
                <div class="stat-label">Total Tradeable</div>
            </div>
        </div>

        <div class="charts-row">
            <div class="chart-container">
                <div class="chart-title">ROI by Opportunity</div>
                <canvas id="roiChart"></canvas>
            </div>
            <div class="chart-container">
                <div class="chart-title">Type Distribution</div>
                <canvas id="typeChart"></canvas>
            </div>
        </div>

        <h2 class="section-title">Opportunities</h2>
        <div class="opps-grid">
            {cards_html}
        </div>

        <footer>
            Data refreshed: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} •
            Minimum ROI threshold: 1.0%
        </footer>
    </div>

    <script>
        // ROI Bar Chart
        const roiCtx = document.getElementById('roiChart').getContext('2d');
        new Chart(roiCtx, {{
            type: 'bar',
            data: {{
                labels: {labels},
                datasets: [{{
                    label: 'ROI %',
                    data: {roi_data},
                    backgroundColor: {roi_data}.map(v => v >= 20 ? '#00ff88' : v >= 10 ? '#ffcc00' : '#ff6b6b'),
                    borderRadius: 6,
                }}]
            }},
            options: {{
                responsive: true,
                plugins: {{
                    legend: {{ display: false }}
                }},
                scales: {{
                    y: {{
                        beginAtZero: true,
                        grid: {{ color: 'rgba(255,255,255,0.1)' }},
                        ticks: {{ color: '#888' }}
                    }},
                    x: {{
                        grid: {{ display: false }},
                        ticks: {{ color: '#888', maxRotation: 45 }}
                    }}
                }}
            }}
        }});

        // Type Pie Chart
        const typeCtx = document.getElementById('typeChart').getContext('2d');
        new Chart(typeCtx, {{
            type: 'doughnut',
            data: {{
                labels: {type_labels},
                datasets: [{{
                    data: {type_values},
                    backgroundColor: ['#00d4ff', '#7b2cbf', '#ffa500', '#00ff88'],
                    borderWidth: 0
                }}]
            }},
            options: {{
                responsive: true,
                plugins: {{
                    legend: {{
                        position: 'bottom',
                        labels: {{ color: '#888' }}
                    }}
                }}
            }}
        }});
    </script>
</body>
</html>
"""

    # Write the HTML file
    with open(output_path, 'w') as f:
        f.write(html_content)

    print(f"Dashboard generated: {output_path}")
    return output_path


def main():
    """Generate and open the dashboard."""
    output = generate_dashboard()
    if output:
        # Open in default browser
        abs_path = os.path.abspath(output)
        webbrowser.open(f'file://{abs_path}')
        print(f"Opening dashboard in browser...")


if __name__ == '__main__':
    main()
