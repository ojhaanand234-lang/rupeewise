from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)

    budgets = db.relationship('MonthlyBudget', backref='user', lazy=True, cascade='all, delete-orphan')
    additional_incomes = db.relationship('AdditionalIncome', backref='user', lazy=True, cascade='all, delete-orphan')
    divisions = db.relationship('ExpenseDivision', backref='user', lazy=True, cascade='all, delete-orphan')
    transactions = db.relationship('Transaction', backref='user', lazy=True, cascade='all, delete-orphan')

class MonthlyBudget(db.Model):
    __tablename__ = 'monthly_budgets'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    month_year = db.Column(db.String(7), nullable=False)
    salary = db.Column(db.Float, default=0.0, nullable=False)

class AdditionalIncome(db.Model):
    __tablename__ = 'additional_incomes'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    month_year = db.Column(db.String(7), nullable=False)
    source = db.Column(db.String(120), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    date = db.Column(db.Date, nullable=False)

class ExpenseDivision(db.Model):
    __tablename__ = 'expense_divisions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    name = db.Column(db.String(80), nullable=False)

    subcategories = db.relationship('Subcategory', backref='division', lazy=True, cascade='all, delete-orphan')
    transactions = db.relationship('Transaction', backref='division', lazy=True)

class Subcategory(db.Model):
    __tablename__ = 'subcategories'
    id = db.Column(db.Integer, primary_key=True)
    division_id = db.Column(db.Integer, db.ForeignKey('expense_divisions.id'), nullable=False)
    name = db.Column(db.String(80), nullable=False)

    transactions = db.relationship('Transaction', backref='subcategory', lazy=True)

class Transaction(db.Model):
    __tablename__ = 'transactions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    division_id = db.Column(db.Integer, db.ForeignKey('expense_divisions.id'), nullable=False)
    subcategory_id = db.Column(db.Integer, db.ForeignKey('subcategories.id'), nullable=False)
    month_year = db.Column(db.String(7), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    date = db.Column(db.Date, nullable=False)

    items = db.relationship('TransactionItem', backref='transaction', lazy=True, cascade='all, delete-orphan')

class TransactionItem(db.Model):
    __tablename__ = 'transaction_items'
    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey('transactions.id'), nullable=False)
    item_name = db.Column(db.String(100), nullable=False)
    item_price = db.Column(db.Float, nullable=False)
