import os
import calendar
from datetime import datetime
import requests


def generate_financial_insights(month_year, current_metrics, prev_metrics=None):
    """
    100% free AI & statistical financial insight generator.
    Uses local anomaly/trend analysis by default, and optionally enriches
    with a free-tier LLM API if GEMINI_API_KEY is configured.
    """
    insights = []

    total_income = current_metrics['total_income']
    total_expenses = current_metrics['total_expenses']
    remaining = current_metrics['remaining_balance']
    savings_rate = current_metrics['savings_rate']
    cat_summary = current_metrics['category_summary']
    txs = current_metrics['transactions']

    if total_income == 0 and total_expenses == 0:
        return {
            "headline": "No financial data recorded for this month yet.",
            "projected_balance": 0.0,
            "insights": [
                "Add your monthly salary in the Income tab and record a few daily expenses to unlock AI spending insights."
            ],
            "source": "Local AI Engine"
        }

    # 1. Highest-spending category analysis
    if cat_summary and total_expenses > 0:
        top_cat = max(cat_summary, key=cat_summary.get)
        top_amt = cat_summary[top_cat]
        top_pct = (top_amt / total_expenses) * 100
        insights.append(
            f"Highest Spending Division: '{top_cat}' accounts for ₹{top_amt:.2f} ({top_pct:.1f}% of total expenses)."
        )
        if top_pct > 45:
            insights.append(
                f"Actionable Tip: '{top_cat}' takes up nearly half your budget. Trimming this division by 15% would save ₹{top_amt * 0.15:.2f} this month."
            )

    # 2. Unusual expense (outlier) detection (> 2x average transaction size)
    if len(txs) >= 3:
        avg_tx = total_expenses / len(txs)
        outliers = [t for t in txs if t.amount > avg_tx * 2.0]
        for o in outliers[:2]:
            insights.append(
                f"Unusual Expense Detected: ₹{o.amount:.2f} on {o.subcategory.name} ({o.date.strftime('%d %b')}) is more than double your average transaction (₹{avg_tx:.2f})."
            )

    # 3. Month-over-Month behavioral comparison
    if prev_metrics and prev_metrics['total_expenses'] > 0:
        prev_exp = prev_metrics['total_expenses']
        diff = total_expenses - prev_exp
        pct_change = (diff / prev_exp) * 100
        if diff > 0:
            insights.append(
                f"Monthly Trend: Total spending increased by ₹{diff:.2f} (+{pct_change:.1f}%) compared to last month."
            )
        elif diff < 0:
            insights.append(
                f"Great Progress: Total spending decreased by ₹{abs(diff):.2f} ({abs(pct_change):.1f}%) compared to last month!"
            )

        # Category-level spike check
        for cat, amt in cat_summary.items():
            prev_cat_amt = prev_metrics['category_summary'].get(cat, 0.0)
            if prev_cat_amt > 0 and amt > prev_cat_amt * 1.25:
                insights.append(
                    f"Category Spike: '{cat}' spending rose from ₹{prev_cat_amt:.0f} last month to ₹{amt:.0f} this month."
                )

    # 4. End-of-Month Balance Projection
    now = datetime.now()
    current_ym = now.strftime('%Y-%m')
    year, month = map(int, month_year.split('-'))
    days_in_month = calendar.monthrange(year, month)[1]

    if month_year == current_ym and now.day > 0:
        current_daily_rate = total_expenses / now.day
        projected_expenses = current_daily_rate * days_in_month
        projected_balance = total_income - projected_expenses
        insights.append(
            f"End-of-Month Forecast: At your current pace of ₹{current_daily_rate:.2f}/day, projected month-end expenses are ₹{projected_expenses:.2f} (Estimated Balance: ₹{projected_balance:.2f})."
        )
    else:
        projected_balance = remaining

    # 5. Savings Health Check
    if total_income > 0:
        if remaining < 0:
            insights.append(
                f"Budget Alert: You have exceeded your monthly income by ₹{abs(remaining):.2f}. Pause non-essential spending immediately."
            )
        elif savings_rate < 20:
            target_save = total_income * 0.20
            gap = target_save - remaining
            insights.append(
                f"Savings Goal: Your savings rate is {savings_rate:.1f}%. Saving ₹{gap:.2f} more will reach the recommended 20% benchmark (₹{target_save:.2f})."
            )
        else:
            insights.append(
                f"Healthy Savings: You are saving {savings_rate:.1f}% of your income (₹{remaining:.2f}), beating the 20% target!"
            )

    # Optional Free-Tier Gemini API Enhancement (only runs if user sets GEMINI_API_KEY)
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    source = "Built-in AI Financial Analyzer (Free & Offline)"
    if api_key:
        try:
            prompt = (
                f"You are a concise personal finance coach. For {month_year}, Income=₹{total_income:.0f}, "
                f"Expenses=₹{total_expenses:.0f}, Balance=₹{remaining:.0f}, Breakdown={cat_summary}. "
                f"Give 2 short, practical bullet-point tips in Indian Rupees (₹)."
            )
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
            resp = requests.post(url, json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=5)
            if resp.status_code == 200:
                ai_text = resp.json()['candidates'][0]['content']['parts'][0]['text'].strip()
                insights.insert(0, f"AI Coach Summary: {ai_text}")
                source = "Gemini Free Tier + Built-in Analyzer"
        except Exception:
            pass  # Silently fall back to built-in analyzer

    headline = (
        f"You have ₹{remaining:.2f} remaining ({savings_rate:.1f}% savings rate)."
        if remaining >= 0
        else f"Deficit warning: Expenses exceed income by ₹{abs(remaining):.2f}."
    )

    return {
        "headline": headline,
        "projected_balance": projected_balance,
        "insights": insights,
        "source": source
    }
