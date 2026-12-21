from datetime import datetime, date
import calendar
import io
import csv
import os
import pandas as pd
from flask import Flask, render_template, redirect, url_for, request, flash, send_file, Response
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from models import (
    db, User, MonthlyBudget, AdditionalIncome,
    ExpenseDivision, Subcategory, Transaction, TransactionItem
)
from ai_advisor import generate_financial_insights

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

db_url = os.environ.get('DATABASE_URL', 'sqlite:///budget.db')
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql+psycopg://", 1)
elif db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)

app.config['SQLALCHEMY_DATABASE_URI'] = db_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db.init_app(app)

class Feedback(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=True)
    author_name = db.Column(db.String(80), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=db.func.current_timestamp())

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "60 per hour"],
    storage_uri="memory://"
)

login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def create_default_categories(user_id):
    defaults = {
        "Food": ["Breakfast", "Lunch", "Dinner", "Snacks"],
        "Travel": ["Train", "Bus", "Auto / Taxi", "Fuel"],
        "Rent & Bills": ["House Rent", "Electricity", "Internet / Mobile"],
        "Shopping": ["Clothes", "Groceries", "Electronics"],
        "Education": ["Books", "Courses", "Stationery"],
        "Entertainment": ["Movies", "Outings", "Subscriptions"]
    }
    for div_name, subs in defaults.items():
        div = ExpenseDivision(user_id=user_id, name=div_name)
        db.session.add(div)
        db.session.flush()
        for sub_name in subs:
            db.session.add(Subcategory(division_id=div.id, name=sub_name))
    db.session.commit()

def get_monthly_metrics(user_id, month_year):
    budget = MonthlyBudget.query.filter_by(user_id=user_id, month_year=month_year).first()
    extra_incomes = AdditionalIncome.query.filter_by(user_id=user_id, month_year=month_year).all()
    txs = Transaction.query.filter_by(user_id=user_id, month_year=month_year).order_by(Transaction.date.desc(), Transaction.id.desc()).all()

    salary = budget.salary if budget else 0.0
    extra_total = sum(i.amount for i in extra_incomes)
    total_income = salary + extra_total
    total_expenses = sum(t.amount for t in txs)
    remaining_balance = total_income - total_expenses
    savings_rate = (remaining_balance / total_income * 100) if total_income > 0 else 0.0

    year, month = map(int, month_year.split('-'))
    days_in_month = calendar.monthrange(year, month)[1]
    avg_daily_spend = total_expenses / days_in_month if days_in_month > 0 else 0.0

    category_summary = {}
    daily_map = {}
    for t in txs:
        div_name = t.division.name
        category_summary[div_name] = category_summary.get(div_name, 0.0) + t.amount
        day_label = t.date.strftime('%d %b')
        daily_map[day_label] = daily_map.get(day_label, 0.0) + t.amount

    sorted_days = sorted(
        [(t.date, t.date.strftime('%d %b')) for t in txs],
        key=lambda x: x[0]
    )
    seen = set()
    daily_labels = []
    daily_values = []
    for _, lbl in sorted_days:
        if lbl not in seen:
            seen.add(lbl)
            daily_labels.append(lbl)
            daily_values.append(daily_map[lbl])

    return {
        "salary": salary,
        "extra_total": extra_total,
        "extra_incomes": extra_incomes,
        "total_income": total_income,
        "total_expenses": total_expenses,
        "remaining_balance": remaining_balance,
        "savings_rate": savings_rate,
        "avg_daily_spend": avg_daily_spend,
        "category_summary": category_summary,
        "daily_labels": daily_labels,
        "daily_values": daily_values,
        "transactions": txs
    }

def get_previous_month_str(month_year):
    year, month = map(int, month_year.split('-'))
    if month == 1:
        return f"{year - 1:04d}-12"
    return f"{year:04d}-{month - 1:02d}"

# ---------------- STARTING PAGE & AUTH ROUTES ----------------
@app.route('/')
def index():
    return render_template('landing.html')

@app.route('/register', methods=['GET', 'POST'])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if request.method == 'POST':
        invite_code = request.form.get('invite_code', '').strip()
        expected_code = os.environ.get('INVITE_CODE')

        if not expected_code or invite_code != expected_code:
            flash('Invalid or missing invite code. Contact the admin for access.', 'danger')
            return redirect(url_for('register'))

        username = request.form.get('username').strip()
        email = request.form.get('email').strip().lower()
        password = request.form.get('password')

        if User.query.filter_by(email=email).first():
            flash('Email already registered. Please log in.', 'warning')
            return redirect(url_for('login'))

        new_user = User(
            username=username,
            email=email,
            password_hash=generate_password_hash(password)
        )
        db.session.add(new_user)
        db.session.commit()

        create_default_categories(new_user.id)
        flash('Registration successful! Please log in.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if request.method == 'POST':
        email = request.form.get('email').strip().lower()
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password.', 'danger')

    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))

# ---------------- RATING & FEEDBACK ROUTE ----------------
@app.route('/feedback', methods=['GET', 'POST'])
@limiter.limit("10 per hour", methods=["POST"])
def feedback():
    if request.method == 'POST':
        try:
            rating = int(request.form.get('rating', 0))
        except ValueError:
            rating = 0

        if rating < 1 or rating > 10:
            flash('Please pick a score between 1 and 10.', 'danger')
            return redirect(url_for('feedback'))

        comment = request.form.get('comment', '').strip()[:500]
        if current_user.is_authenticated:
            author_name = current_user.username
            user_id = current_user.id
        else:
            author_name = (request.form.get('author_name', '').strip() or 'Visitor')[:50]
            user_id = None

        new_feedback = Feedback(
            user_id=user_id,
            author_name=author_name,
            rating=rating,
            comment=comment
        )
        db.session.add(new_feedback)
        db.session.commit()
        flash('Thank you for rating RupeeWise!', 'success')
        return redirect(url_for('feedback'))

    reviews = Feedback.query.order_by(Feedback.created_at.desc()).all()
    avg_rating = round(sum(r.rating for r in reviews) / len(reviews), 1) if reviews else 0
    return render_template('feedback.html', reviews=reviews, avg_rating=avg_rating)

# ---------------- ADMIN ROUTES (OWNER ONLY) ----------------
@app.route('/admin')
@login_required
def admin_panel():
    if current_user.id != 1:
        flash('Access denied. Admin only.', 'danger')
        return redirect(url_for('dashboard'))

    users = User.query.order_by(User.id.asc()).all()
    total_tx = Transaction.query.count()
    reviews = Feedback.query.order_by(Feedback.created_at.desc()).all()
    return render_template('admin.html', users=users, total_tx=total_tx, reviews=reviews)

@app.route('/admin/delete_feedback/<int:fb_id>')
@login_required
def delete_feedback(fb_id):
    if current_user.id != 1:
        flash('Access denied.', 'danger')
        return redirect(url_for('dashboard'))

    fb = Feedback.query.get_or_404(fb_id)
    db.session.delete(fb)
    db.session.commit()
    flash('Rating deleted.', 'info')
    return redirect(url_for('admin_panel'))

# ---------------- DASHBOARD ROUTE ----------------
@app.route('/dashboard')
@login_required
def dashboard():
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    metrics = get_monthly_metrics(current_user.id, selected_month)
    prev_month = get_previous_month_str(selected_month)
    prev_metrics = get_monthly_metrics(current_user.id, prev_month)
    ai_report = generate_financial_insights(selected_month, metrics, prev_metrics)

    return render_template(
        'dashboard.html',
        selected_month=selected_month,
        recent_transactions=metrics['transactions'][:7],
        ai_report=ai_report,
        **metrics
    )

# ---------------- INCOME ROUTES ----------------
@app.route('/income')
@login_required
def income():
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    budget = MonthlyBudget.query.filter_by(user_id=current_user.id, month_year=selected_month).first()
    extra_incomes = AdditionalIncome.query.filter_by(user_id=current_user.id, month_year=selected_month).order_by(AdditionalIncome.date.desc()).all()

    salary = budget.salary if budget else 0.0
    extra_total = sum(item.amount for item in extra_incomes)
    total_income = salary + extra_total

    return render_template(
        'income.html',
        selected_month=selected_month,
        budget=budget,
        extra_incomes=extra_incomes,
        salary=salary,
        extra_total=extra_total,
        total_income=total_income,
        today=date.today().strftime('%Y-%m-%d')
    )

@app.route('/save_salary', methods=['POST'])
@login_required
def save_salary():
    month_year = request.form.get('month_year')
    salary = float(request.form.get('salary', 0))

    budget = MonthlyBudget.query.filter_by(user_id=current_user.id, month_year=month_year).first()
    if budget:
        budget.salary = salary
    else:
        budget = MonthlyBudget(user_id=current_user.id, month_year=month_year, salary=salary)
        db.session.add(budget)

    db.session.commit()
    flash('Monthly salary updated!', 'success')
    return redirect(url_for('income', month=month_year))

@app.route('/add_income', methods=['POST'])
@login_required
def add_income():
    month_year = request.form.get('month_year')
    source = request.form.get('source').strip()
    amount = float(request.form.get('amount', 0))
    inc_date = datetime.strptime(request.form.get('date'), '%Y-%m-%d').date()

    new_inc = AdditionalIncome(
        user_id=current_user.id,
        month_year=month_year,
        source=source,
        amount=amount,
        date=inc_date
    )
    db.session.add(new_inc)
    db.session.commit()
    flash('Additional income added!', 'success')
    return redirect(url_for('income', month=month_year))

@app.route('/delete_income/<int:income_id>')
@login_required
def delete_income(income_id):
    month_year = request.args.get('month', datetime.now().strftime('%Y-%m'))
    inc = AdditionalIncome.query.filter_by(id=income_id, user_id=current_user.id).first_or_404()
    db.session.delete(inc)
    db.session.commit()
    flash('Income record deleted.', 'info')
    return redirect(url_for('income', month=month_year))

# ---------------- TRANSACTION ROUTES ----------------
@app.route('/transactions')
@login_required
def transactions():
    selected_month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    divisions = ExpenseDivision.query.filter_by(user_id=current_user.id).all()
    txs = Transaction.query.filter_by(user_id=current_user.id, month_year=selected_month).order_by(Transaction.date.desc(), Transaction.id.desc()).all()
    total_expenses = sum(t.amount for t in txs)

    return render_template(
        'transactions.html',
        selected_month=selected_month,
        divisions=divisions,
        transactions=txs,
        total_expenses=total_expenses,
        today=date.today().strftime('%Y-%m-%d')
    )

@app.route('/add_transaction', methods=['POST'])
@login_required
def add_transaction():
    division_id = int(request.form.get('division_id'))
    subcategory_id = int(request.form.get('subcategory_id'))
    amount = float(request.form.get('amount'))
    tx_date = datetime.strptime(request.form.get('date'), '%Y-%m-%d').date()
    month_year = tx_date.strftime('%Y-%m')
    description = request.form.get('description', '').strip()

    item_names = request.form.getlist('item_name[]')
    item_prices = request.form.getlist('item_price[]')

    items_sum = 0.0
    valid_items = []
    for name, price in zip(item_names, item_prices):
        if name.strip() and price:
            p = float(price)
            items_sum += p
            valid_items.append((name.strip(), p))

    new_tx = Transaction(
        user_id=current_user.id,
        division_id=division_id,
        subcategory_id=subcategory_id,
        month_year=month_year,
        amount=amount,
        description=description,
        date=tx_date
    )
    db.session.add(new_tx)
    db.session.flush()

    for name, p in valid_items:
        db.session.add(TransactionItem(transaction_id=new_tx.id, item_name=name, item_price=p))

    db.session.commit()

    if valid_items and abs(items_sum - amount) > 0.01:
        flash(f'Expense saved, but note: itemised sum (₹{items_sum:.2f}) differs from total (₹{amount:.2f}).', 'warning')
    else:
        flash('Expense transaction recorded!', 'success')

    return redirect(url_for('transactions', month=month_year))

@app.route('/delete_transaction/<int:tx_id>')
@login_required
def delete_transaction(tx_id):
    month_year = request.args.get('month', datetime.now().strftime('%Y-%m'))
    tx = Transaction.query.filter_by(id=tx_id, user_id=current_user.id).first_or_404()
    db.session.delete(tx)
    db.session.commit()
    flash('Transaction deleted.', 'info')
    return redirect(url_for('transactions', month=month_year))

# ---------------- CATEGORY ROUTES ----------------
@app.route('/categories')
@login_required
def categories():
    divisions = ExpenseDivision.query.filter_by(user_id=current_user.id).all()
    return render_template('categories.html', divisions=divisions)

@app.route('/add_division', methods=['POST'])
@login_required
def add_division():
    name = request.form.get('name').strip()
    if name:
        db.session.add(ExpenseDivision(user_id=current_user.id, name=name))
        db.session.commit()
        flash(f'Division "{name}" created!', 'success')
    return redirect(url_for('categories'))

@app.route('/delete_division/<int:div_id>')
@login_required
def delete_division(div_id):
    div = ExpenseDivision.query.filter_by(id=div_id, user_id=current_user.id).first_or_404()
    db.session.delete(div)
    db.session.commit()
    flash('Division deleted.', 'info')
    return redirect(url_for('categories'))

@app.route('/add_subcategory/<int:div_id>', methods=['POST'])
@login_required
def add_subcategory(div_id):
    div = ExpenseDivision.query.filter_by(id=div_id, user_id=current_user.id).first_or_404()
    name = request.form.get('name').strip()
    if name:
        db.session.add(Subcategory(division_id=div.id, name=name))
        db.session.commit()
        flash(f'Subcategory "{name}" added to {div.name}!', 'success')
    return redirect(url_for('categories'))

@app.route('/delete_subcategory/<int:sub_id>')
@login_required
def delete_subcategory(sub_id):
    sub = Subcategory.query.get_or_404(sub_id)
    if sub.division.user_id == current_user.id:
        db.session.delete(sub)
        db.session.commit()
        flash('Subcategory removed.', 'info')
    return redirect(url_for('categories'))

# ---------------- HISTORY & COMPARISON ROUTE ----------------
@app.route('/history')
@login_required
def history():
    now = datetime.now()
    default_b = now.strftime('%Y-%m')
    prev_year = now.year if now.month > 1 else now.year - 1
    prev_month = now.month - 1 if now.month > 1 else 12
    default_a = f"{prev_year:04d}-{prev_month:02d}"

    month_a = request.args.get('month_a', default_a)
    month_b = request.args.get('month_b', default_b)

    metrics_a = get_monthly_metrics(current_user.id, month_a)
    metrics_b = get_monthly_metrics(current_user.id, month_b)

    all_categories = sorted(set(list(metrics_a['category_summary'].keys()) + list(metrics_b['category_summary'].keys())))

    budget_months = [b.month_year for b in MonthlyBudget.query.filter_by(user_id=current_user.id).all()]
    tx_months = [t.month_year for t in Transaction.query.filter_by(user_id=current_user.id).all()]
    recorded_months = sorted(set(budget_months + tx_months), reverse=True)

    return render_template(
        'history.html',
        month_a=month_a,
        month_b=month_b,
        metrics_a=metrics_a,
        metrics_b=metrics_b,
        all_categories=all_categories,
        recorded_months=recorded_months
    )

# ---------------- REPORT EXPORT ROUTES ----------------
@app.route('/export/csv')
@login_required
def export_csv():
    month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    metrics = get_monthly_metrics(current_user.id, month)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['Date', 'Division', 'Subcategory', 'Description', 'Amount (INR)'])
    for tx in metrics['transactions']:
        writer.writerow([
            tx.date.strftime('%Y-%m-%d'),
            tx.division.name,
            tx.subcategory.name,
            tx.description or '',
            f"{tx.amount:.2f}"
        ])

    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': f'attachment;filename=rupeewise_report_{month}.csv'}
    )

@app.route('/export/excel')
@login_required
def export_excel():
    month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    metrics = get_monthly_metrics(current_user.id, month)

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        summary_df = pd.DataFrame([
            {'Metric': 'Month', 'Value': month},
            {'Metric': 'Base Salary (INR)', 'Value': metrics['salary']},
            {'Metric': 'Additional Income (INR)', 'Value': metrics['extra_total']},
            {'Metric': 'Total Income (INR)', 'Value': metrics['total_income']},
            {'Metric': 'Total Expenses (INR)', 'Value': metrics['total_expenses']},
            {'Metric': 'Remaining Balance (INR)', 'Value': metrics['remaining_balance']},
            {'Metric': 'Savings Rate (%)', 'Value': round(metrics['savings_rate'], 2)},
            {'Metric': 'Average Daily Spend (INR)', 'Value': round(metrics['avg_daily_spend'], 2)}
        ])
        summary_df.to_excel(writer, sheet_name='Monthly Summary', index=False)

        cat_rows = [{'Division': k, 'Total Spent (INR)': v} for k, v in metrics['category_summary'].items()]
        pd.DataFrame(cat_rows or [{'Division': 'None', 'Total Spent (INR)': 0}]).to_excel(
            writer, sheet_name='Category Summary', index=False
        )

        tx_rows = [
            {
                'Date': t.date.strftime('%Y-%m-%d'),
                'Division': t.division.name,
                'Subcategory': t.subcategory.name,
                'Description': t.description or '',
                'Amount (INR)': t.amount
            }
            for t in metrics['transactions']
        ]
        pd.DataFrame(tx_rows or [{'Date': '-', 'Division': '-', 'Subcategory': '-', 'Description': 'No records', 'Amount (INR)': 0}]).to_excel(
            writer, sheet_name='Transactions', index=False
        )

    output.seek(0)
    return send_file(
        output,
        download_name=f'rupeewise_report_{month}.xlsx',
        as_attachment=True,
        mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

@app.route('/export/pdf')
@login_required
def export_pdf():
    month = request.args.get('month', datetime.now().strftime('%Y-%m'))
    metrics = get_monthly_metrics(current_user.id, month)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4)
    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(f"RupeeWise - Monthly Financial Report ({month})", styles['Title']))
    elements.append(Paragraph(f"User: {current_user.username} | Generated on: {date.today().strftime('%Y-%m-%d')}", styles['Normal']))
    elements.append(Spacer(1, 16))

    summary_data = [
        ['Financial Metric', 'Amount'],
        ['Base Salary', f"Rs. {metrics['salary']:.2f}"],
        ['Additional Income', f"Rs. {metrics['extra_total']:.2f}"],
        ['Total Income', f"Rs. {metrics['total_income']:.2f}"],
        ['Total Expenses', f"Rs. {metrics['total_expenses']:.2f}"],
        ['Remaining Balance', f"Rs. {metrics['remaining_balance']:.2f}"],
        ['Savings Rate', f"{metrics['savings_rate']:.1f}%"]
    ]
    t1 = Table(summary_data, colWidths=[240, 200])
    t1.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#4f46e5')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('PADDING', (0, 0), (-1, -1), 6)
    ]))
    elements.append(t1)
    elements.append(Spacer(1, 18))

    elements.append(Paragraph("Recorded Transactions", styles['Heading2']))
    tx_data = [['Date', 'Division', 'Subcategory', 'Description', 'Amount']]
    for tx in metrics['transactions']:
        tx_data.append([
            tx.date.strftime('%Y-%m-%d'),
            tx.division.name,
            tx.subcategory.name,
            (tx.description or '-')[:30],
            f"Rs. {tx.amount:.2f}"
        ])
    if len(tx_data) == 1:
        tx_data.append(['-', '-', '-', 'No transactions recorded', 'Rs. 0.00'])

    t2 = Table(tx_data, colWidths=[75, 95, 95, 120, 80])
    t2.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0f172a')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.grey),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('PADDING', (0, 0), (-1, -1), 5)
    ]))
    elements.append(t2)

    doc.build(elements)
    buffer.seek(0)
    return send_file(
        buffer,
        download_name=f'rupeewise_report_{month}.pdf',
        as_attachment=True,
        mimetype='application/pdf'
    )

with app.app_context():
    db.create_all()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=os.environ.get('FLASK_DEBUG') == '1')
