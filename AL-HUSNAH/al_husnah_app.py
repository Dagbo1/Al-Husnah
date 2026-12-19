"""AL-HUSNAH business management prototype."""

from __future__ import annotations

import argparse
import sqlite3
import tkinter as tk
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from tkinter import messagebox, ttk


APP_TITLE = "AL-HUSNAH Business Management System"
DB_PATH = Path(__file__).with_name("al_husnah.db")
ACCOUNTS = ("Cash", "OPay", "Moniepoint", "Bank")
CATEGORIES = ("Frozen Foods", "Snacks", "Ingredients", "Other")
POS_TYPES = {
    "Cash deposit": "deposit",
    "Cash withdrawal": "withdrawal",
    "Customer advance given": "advance_out",
    "Advance repayment": "advance_repayment",
    "People's money received": "funds_received",
    "People's money returned": "funds_returned",
    "Account transfer": "transfer",
    "POS charge earned": "charge",
    "Reconcile account balance": "reconciliation",
}
WALLET_ACCOUNTS = ("OPay", "Moniepoint", "Bank")


def _decimal(value: object, label: str) -> Decimal:
    try:
        result = Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        raise ValueError(f"Enter a valid {label}.") from None
    if not result.is_finite():
        raise ValueError(f"Enter a valid {label}.")
    return result


def parse_money_kobo(value: object) -> int:
    amount = _decimal(value, "amount")
    if amount < 0:
        raise ValueError("Amount cannot be negative.")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def parse_quantity(value: object) -> Decimal:
    quantity = _decimal(value, "quantity")
    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")
    return quantity


def format_money(amount_kobo: int | None) -> str:
    amount = Decimal(amount_kobo or 0) / 100
    return f"₦{amount:,.2f}"


def format_quantity(quantity: float | Decimal) -> str:
    return f"{Decimal(str(quantity)):,.3f}".rstrip("0").rstrip(".")


def _line_total(quantity: Decimal, unit_price_kobo: int) -> int:
    return int((quantity * unit_price_kobo).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _now() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


class BusinessDatabase:
    """SQLite-backed transaction rules shared by the interface and tests."""

    def __init__(self, path: str | Path = DB_PATH, seed_demo: bool = True):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()
        if seed_demo:
            self.seed_demo_data()

    def close(self) -> None:
        self.connection.close()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                category TEXT NOT NULL,
                unit TEXT NOT NULL,
                stock REAL NOT NULL DEFAULT 0 CHECK (stock >= 0),
                unit_cost_kobo INTEGER NOT NULL DEFAULT 0 CHECK (unit_cost_kobo >= 0),
                sale_price_kobo INTEGER NOT NULL CHECK (sale_price_kobo >= 0)
            );
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                phone TEXT
            );
            CREATE TABLE IF NOT EXISTS suppliers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE
            );
            CREATE TABLE IF NOT EXISTS account_balances (
                name TEXT PRIMARY KEY,
                balance_kobo INTEGER NOT NULL DEFAULT 0 CHECK (balance_kobo >= 0)
            );
            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
                product_id INTEGER NOT NULL REFERENCES products(id),
                quantity REAL NOT NULL CHECK (quantity > 0),
                unit_cost_kobo INTEGER NOT NULL CHECK (unit_cost_kobo >= 0),
                total_kobo INTEGER NOT NULL CHECK (total_kobo >= 0),
                paid_kobo INTEGER NOT NULL CHECK (paid_kobo >= 0),
                account TEXT NOT NULL,
                CHECK (paid_kobo <= total_kobo)
            );
            CREATE TABLE IF NOT EXISTS supplier_payments (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
                amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0),
                account TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                customer_id INTEGER REFERENCES customers(id),
                total_kobo INTEGER NOT NULL CHECK (total_kobo >= 0),
                paid_kobo INTEGER NOT NULL CHECK (paid_kobo >= 0),
                account TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                CHECK (paid_kobo <= total_kobo)
            );
            CREATE TABLE IF NOT EXISTS sale_items (
                id INTEGER PRIMARY KEY,
                sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
                product_id INTEGER NOT NULL REFERENCES products(id),
                quantity REAL NOT NULL CHECK (quantity > 0),
                unit_price_kobo INTEGER NOT NULL CHECK (unit_price_kobo >= 0),
                line_total_kobo INTEGER NOT NULL CHECK (line_total_kobo >= 0),
                cost_total_kobo INTEGER NOT NULL CHECK (cost_total_kobo >= 0)
            );
            CREATE TABLE IF NOT EXISTS customer_payments (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                customer_id INTEGER NOT NULL REFERENCES customers(id),
                amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0),
                account TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                description TEXT NOT NULL,
                amount_kobo INTEGER NOT NULL CHECK (amount_kobo > 0),
                account TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pos_transactions (
                id INTEGER PRIMARY KEY,
                created_at TEXT NOT NULL,
                kind TEXT NOT NULL,
                account TEXT NOT NULL,
                transfer_to TEXT,
                amount_kobo INTEGER NOT NULL,
                fee_kobo INTEGER NOT NULL DEFAULT 0 CHECK (fee_kobo >= 0),
                customer_name TEXT,
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_sales_created_at ON sales(created_at);
            CREATE INDEX IF NOT EXISTS idx_purchases_created_at ON purchases(created_at);
            CREATE INDEX IF NOT EXISTS idx_pos_created_at ON pos_transactions(created_at);
            """
        )
        with self.connection:
            for account in ACCOUNTS:
                self.connection.execute(
                    "INSERT OR IGNORE INTO account_balances(name, balance_kobo) VALUES (?, 0)",
                    (account,),
                )

    def seed_demo_data(self) -> None:
        existing = self.connection.execute(
            "SELECT (SELECT COUNT(*) FROM products) + (SELECT COUNT(*) FROM sales)"
        ).fetchone()[0]
        if existing:
            return

        with self.connection:
            for account, naira in (("Cash", 600_000), ("OPay", 400_000), ("Moniepoint", 250_000), ("Bank", 800_000)):
                self.connection.execute(
                    "UPDATE account_balances SET balance_kobo = ? WHERE name = ?",
                    (naira * 100, account),
                )

        chicken_id = self.add_product("Frozen Chicken", "Frozen Foods", "Carton", 25_000_00)
        fish_id = self.add_product("Frozen Mackerel", "Frozen Foods", "KG", 7_000_00)
        puff_id = self.add_product("Puff-Puff", "Snacks", "Piece", 450_00)
        eggroll_id = self.add_product("Eggroll", "Snacks", "Piece", 700_00)
        customer_one = self.add_customer("Sample Customer A", "08000000001")
        customer_two = self.add_customer("Sample Customer B", "08000000002")

        self.record_purchase(chicken_id, "8", 19_500_00, "Sample Frozen Foods Supplier", 100_000_00, "Cash")
        self.record_purchase(fish_id, "25", 5_600_00, "Sample Frozen Foods Supplier", 140_000_00, "Cash")
        self.record_purchase(puff_id, "80", 250_00, "Sample Snacks Supplier", 20_000_00, "Cash")
        self.record_purchase(eggroll_id, "40", 400_00, "Sample Snacks Supplier", 16_000_00, "Cash")
        self.record_sale(chicken_id, "2", 25_000_00, 40_000_00, "Cash", customer_one, "Demo credit sale")
        self.record_sale(fish_id, "4", 7_000_00, 28_000_00, "OPay", customer_two)
        self.record_sale(puff_id, "10", 450_00, 4_500_00, "Cash")
        self.record_pos_transaction("charge", 2_000_00, account="Cash", note="Sample POS service charge")
        self.record_pos_transaction(
            "advance_out", 10_000_00, account="OPay", customer_name="Sample Customer B", note="Sample customer advance"
        )

    def add_product(
        self, name: str, category: str, unit: str, sale_price_kobo: int
    ) -> int:
        name = name.strip()
        if not name or not unit.strip():
            raise ValueError("Product name and unit are required.")
        if category not in CATEGORIES:
            raise ValueError("Choose a valid product category.")
        if sale_price_kobo < 0:
            raise ValueError("Selling price cannot be negative.")
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO products(name, category, unit, sale_price_kobo) VALUES (?, ?, ?, ?)",
                (name, category, unit.strip(), sale_price_kobo),
            )
        return int(cursor.lastrowid)

    def add_customer(self, name: str, phone: str = "") -> int:
        name = name.strip()
        if not name:
            raise ValueError("Customer name is required.")
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO customers(name, phone) VALUES (?, ?)", (name, phone.strip() or None)
            )
        return int(cursor.lastrowid)

    def _supplier_id(self, name: str) -> int:
        name = name.strip()
        if not name:
            raise ValueError("Supplier name is required.")
        row = self.connection.execute("SELECT id FROM suppliers WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if row:
            return int(row["id"])
        cursor = self.connection.execute("INSERT INTO suppliers(name) VALUES (?)", (name,))
        return int(cursor.lastrowid)

    def _change_account(self, account: str, delta_kobo: int) -> None:
        if account not in ACCOUNTS:
            raise ValueError("Choose a valid business account.")
        row = self.connection.execute(
            "SELECT balance_kobo FROM account_balances WHERE name = ?", (account,)
        ).fetchone()
        new_balance = int(row["balance_kobo"]) + delta_kobo
        if new_balance < 0:
            raise ValueError(f"{account} does not have enough balance for this transaction.")
        self.connection.execute(
            "UPDATE account_balances SET balance_kobo = ? WHERE name = ?", (new_balance, account)
        )

    def record_purchase(
        self,
        product_id: int,
        quantity: object,
        unit_cost_kobo: int,
        supplier_name: str,
        paid_kobo: int,
        account: str = "Cash",
        created_at: str | None = None,
    ) -> int:
        qty = parse_quantity(quantity)
        if unit_cost_kobo < 0 or paid_kobo < 0:
            raise ValueError("Purchase amounts cannot be negative.")
        total_kobo = _line_total(qty, unit_cost_kobo)
        if paid_kobo > total_kobo:
            raise ValueError("Amount paid cannot exceed the purchase total.")
        with self.connection:
            product = self.connection.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if product is None:
                raise ValueError("Choose an existing product.")
            supplier_id = self._supplier_id(supplier_name)
            old_stock = Decimal(str(product["stock"]))
            new_stock = old_stock + qty
            weighted_cost = (
                old_stock * int(product["unit_cost_kobo"]) + qty * unit_cost_kobo
            ) / new_stock
            average_cost = int(weighted_cost.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            self._change_account(account, -paid_kobo)
            self.connection.execute(
                "UPDATE products SET stock = ?, unit_cost_kobo = ? WHERE id = ?",
                (float(new_stock), average_cost, product_id),
            )
            cursor = self.connection.execute(
                """INSERT INTO purchases
                   (created_at, supplier_id, product_id, quantity, unit_cost_kobo, total_kobo, paid_kobo, account)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (created_at or _now(), supplier_id, product_id, float(qty), unit_cost_kobo, total_kobo, paid_kobo, account),
            )
        return int(cursor.lastrowid)

    def record_sale(
        self,
        product_id: int,
        quantity: object,
        unit_price_kobo: int,
        paid_kobo: int,
        account: str = "Cash",
        customer_id: int | None = None,
        note: str = "",
        created_at: str | None = None,
    ) -> int:
        qty = parse_quantity(quantity)
        if unit_price_kobo < 0 or paid_kobo < 0:
            raise ValueError("Sale amounts cannot be negative.")
        total_kobo = _line_total(qty, unit_price_kobo)
        if total_kobo <= 0:
            raise ValueError("Sale total must be greater than zero.")
        if paid_kobo > total_kobo:
            raise ValueError("Amount received cannot exceed the sale total.")
        if paid_kobo and account not in ACCOUNTS:
            raise ValueError("Choose a valid account for the payment received.")

        with self.connection:
            product = self.connection.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if product is None:
                raise ValueError("Choose an existing product.")
            stock = Decimal(str(product["stock"]))
            if stock < qty:
                raise ValueError(f"Insufficient stock. Available: {format_quantity(stock)} {product['unit']}.")
            if paid_kobo < total_kobo and customer_id is None:
                raise ValueError("Select a customer when recording a credit sale.")
            if customer_id is not None and not self.connection.execute(
                "SELECT 1 FROM customers WHERE id = ?", (customer_id,)
            ).fetchone():
                raise ValueError("Choose an existing customer.")

            cost_total = _line_total(qty, int(product["unit_cost_kobo"]))
            cursor = self.connection.execute(
                """INSERT INTO sales(created_at, customer_id, total_kobo, paid_kobo, account, note)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (created_at or _now(), customer_id, total_kobo, paid_kobo, account, note.strip()),
            )
            sale_id = int(cursor.lastrowid)
            self.connection.execute(
                """INSERT INTO sale_items
                   (sale_id, product_id, quantity, unit_price_kobo, line_total_kobo, cost_total_kobo)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (sale_id, product_id, float(qty), unit_price_kobo, total_kobo, cost_total),
            )
            self.connection.execute("UPDATE products SET stock = stock - ? WHERE id = ?", (float(qty), product_id))
            if paid_kobo:
                self._change_account(account, paid_kobo)
        return sale_id

    def pay_customer_debt(
        self, customer_id: int, amount_kobo: int, account: str = "Cash", created_at: str | None = None
    ) -> None:
        if amount_kobo <= 0:
            raise ValueError("Repayment must be greater than zero.")
        with self.connection:
            debt = self._customer_balance(customer_id)
            if debt <= 0:
                raise ValueError("This customer has no outstanding debt.")
            if amount_kobo > debt:
                raise ValueError(f"Repayment exceeds the outstanding debt of {format_money(debt)}.")
            self._change_account(account, amount_kobo)
            self.connection.execute(
                """INSERT INTO customer_payments(created_at, customer_id, amount_kobo, account)
                   VALUES (?, ?, ?, ?)""",
                (created_at or _now(), customer_id, amount_kobo, account),
            )

    def _customer_balance(self, customer_id: int) -> int:
        row = self.connection.execute(
            """SELECT COALESCE((SELECT SUM(total_kobo - paid_kobo) FROM sales WHERE customer_id = ?), 0)
                    - COALESCE((SELECT SUM(amount_kobo) FROM customer_payments WHERE customer_id = ?), 0) AS balance""",
            (customer_id, customer_id),
        ).fetchone()
        return int(row["balance"])

    def pay_supplier_bill(
        self, supplier_id: int, amount_kobo: int, account: str = "Cash", created_at: str | None = None
    ) -> None:
        if amount_kobo <= 0:
            raise ValueError("Payment must be greater than zero.")
        with self.connection:
            supplier = self.connection.execute("SELECT id FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            if supplier is None:
                raise ValueError("Choose an existing supplier.")
            due = self._supplier_balance(supplier_id)
            if amount_kobo > due:
                raise ValueError(f"Payment exceeds the outstanding supplier balance of {format_money(due)}.")
            self._change_account(account, -amount_kobo)
            self.connection.execute(
                """INSERT INTO supplier_payments(created_at, supplier_id, amount_kobo, account)
                   VALUES (?, ?, ?, ?)""",
                (created_at or _now(), supplier_id, amount_kobo, account),
            )

    def _supplier_balance(self, supplier_id: int) -> int:
        row = self.connection.execute(
            """SELECT COALESCE((SELECT SUM(total_kobo - paid_kobo) FROM purchases WHERE supplier_id = ?), 0)
                    - COALESCE((SELECT SUM(amount_kobo) FROM supplier_payments WHERE supplier_id = ?), 0) AS balance""",
            (supplier_id, supplier_id),
        ).fetchone()
        return int(row["balance"])

    def record_expense(
        self, description: str, amount_kobo: int, account: str = "Cash", created_at: str | None = None
    ) -> None:
        description = description.strip()
        if not description:
            raise ValueError("Expense description is required.")
        if amount_kobo <= 0:
            raise ValueError("Expense amount must be greater than zero.")
        with self.connection:
            self._change_account(account, -amount_kobo)
            self.connection.execute(
                "INSERT INTO expenses(created_at, description, amount_kobo, account) VALUES (?, ?, ?, ?)",
                (created_at or _now(), description, amount_kobo, account),
            )

    def record_pos_transaction(
        self,
        kind: str,
        amount_kobo: int,
        fee_kobo: int = 0,
        account: str = "Cash",
        transfer_to: str | None = None,
        customer_name: str = "",
        note: str = "",
        created_at: str | None = None,
    ) -> None:
        supported = {value for value in POS_TYPES.values() if value != "reconciliation"}
        if kind not in supported:
            raise ValueError("Choose a valid POS transaction type.")
        if amount_kobo <= 0 or fee_kobo < 0:
            raise ValueError("Amount must be greater than zero and charges cannot be negative.")
        if kind in ("deposit", "withdrawal") and fee_kobo > amount_kobo:
            raise ValueError("POS charge cannot be greater than the transaction amount.")
        customer_name = customer_name.strip()
        if kind in ("advance_out", "advance_repayment", "funds_received", "funds_returned") and not customer_name:
            raise ValueError("Enter the customer's name for this transaction.")
        if kind == "transfer" and (transfer_to not in ACCOUNTS or transfer_to == account):
            raise ValueError("Choose a different destination account for the transfer.")
        if kind in ("deposit", "withdrawal") and account not in WALLET_ACCOUNTS:
            raise ValueError("Choose OPay, Moniepoint or Bank as the POS wallet.")

        with self.connection:
            if kind == "deposit":
                self._change_account("Cash", amount_kobo + fee_kobo)
                self._change_account(account, -amount_kobo)
            elif kind == "withdrawal":
                self._change_account(account, amount_kobo)
                self._change_account("Cash", -(amount_kobo - fee_kobo))
            elif kind == "advance_out":
                self._change_account(account, -amount_kobo)
            elif kind == "advance_repayment":
                outstanding = self._pos_customer_balance(customer_name, "advance_out", "advance_repayment")
                if amount_kobo > outstanding:
                    raise ValueError(f"Repayment exceeds this customer's POS advance of {format_money(outstanding)}.")
                self._change_account(account, amount_kobo)
            elif kind == "funds_received":
                self._change_account(account, amount_kobo)
            elif kind == "funds_returned":
                outstanding = self._pos_customer_balance(customer_name, "funds_received", "funds_returned")
                if amount_kobo > outstanding:
                    raise ValueError(f"Return exceeds this customer's held funds of {format_money(outstanding)}.")
                self._change_account(account, -amount_kobo)
            elif kind == "transfer":
                self._change_account(account, -amount_kobo)
                self._change_account(transfer_to or "", amount_kobo)
            elif kind == "charge":
                self._change_account(account, amount_kobo)

            self.connection.execute(
                """INSERT INTO pos_transactions
                   (created_at, kind, account, transfer_to, amount_kobo, fee_kobo, customer_name, note)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (created_at or _now(), kind, account, transfer_to, amount_kobo, fee_kobo, customer_name or None, note.strip()),
            )

    def reconcile_account(
        self, account: str, actual_balance_kobo: int, note: str = "", created_at: str | None = None
    ) -> None:
        if account not in ACCOUNTS:
            raise ValueError("Choose a valid business account.")
        if actual_balance_kobo < 0:
            raise ValueError("Actual balance cannot be negative.")
        with self.connection:
            row = self.connection.execute(
                "SELECT balance_kobo FROM account_balances WHERE name = ?", (account,)
            ).fetchone()
            difference = actual_balance_kobo - int(row["balance_kobo"])
            self.connection.execute(
                "UPDATE account_balances SET balance_kobo = ? WHERE name = ?", (actual_balance_kobo, account)
            )
            self.connection.execute(
                """INSERT INTO pos_transactions
                   (created_at, kind, account, amount_kobo, note) VALUES (?, 'reconciliation', ?, ?, ?)""",
                (created_at or _now(), account, difference, note.strip() or "Balance reconciliation"),
            )

    def _pos_customer_balance(self, name: str, increase_kind: str, decrease_kind: str) -> int:
        row = self.connection.execute(
            """SELECT COALESCE(SUM(CASE WHEN kind = ? THEN amount_kobo
                                           WHEN kind = ? THEN -amount_kobo ELSE 0 END), 0) AS balance
               FROM pos_transactions WHERE customer_name = ? COLLATE NOCASE""",
            (increase_kind, decrease_kind, name),
        ).fetchone()
        return int(row["balance"])

    def pos_obligations(self) -> dict[str, int]:
        rows = self.connection.execute(
            """SELECT customer_name,
                      SUM(CASE WHEN kind = 'advance_out' THEN amount_kobo
                               WHEN kind = 'advance_repayment' THEN -amount_kobo ELSE 0 END) AS advances,
                      SUM(CASE WHEN kind = 'funds_received' THEN amount_kobo
                               WHEN kind = 'funds_returned' THEN -amount_kobo ELSE 0 END) AS held_funds
               FROM pos_transactions WHERE customer_name IS NOT NULL GROUP BY customer_name"""
        )
        totals = {"advances": 0, "held_funds": 0}
        for row in rows:
            totals["advances"] += max(0, int(row["advances"] or 0))
            totals["held_funds"] += max(0, int(row["held_funds"] or 0))
        return totals

    def products(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("SELECT * FROM products ORDER BY category, name"))

    def customers(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("SELECT * FROM customers ORDER BY name"))

    def suppliers(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("SELECT * FROM suppliers ORDER BY name"))

    def account_balances(self) -> list[sqlite3.Row]:
        return list(self.connection.execute("SELECT * FROM account_balances ORDER BY name"))

    def customer_balances(self) -> list[sqlite3.Row]:
        rows = self.connection.execute(
            """SELECT c.id, c.name, c.phone,
                      COALESCE((SELECT SUM(s.total_kobo - s.paid_kobo) FROM sales s WHERE s.customer_id = c.id), 0)
                      - COALESCE((SELECT SUM(p.amount_kobo) FROM customer_payments p WHERE p.customer_id = c.id), 0) AS balance
               FROM customers c ORDER BY c.name"""
        )
        return [row for row in rows if int(row["balance"]) > 0]

    def supplier_balances(self) -> list[sqlite3.Row]:
        rows = self.connection.execute(
            """SELECT s.id, s.name,
                      COALESCE((SELECT SUM(p.total_kobo - p.paid_kobo) FROM purchases p WHERE p.supplier_id = s.id), 0)
                      - COALESCE((SELECT SUM(sp.amount_kobo) FROM supplier_payments sp WHERE sp.supplier_id = s.id), 0) AS balance
               FROM suppliers s ORDER BY s.name"""
        )
        return [row for row in rows if int(row["balance"]) > 0]

    def sales(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(self.connection.execute(
            """SELECT s.id, s.created_at, COALESCE(c.name, 'Walk-in') AS customer,
                 p.name AS product, si.quantity, p.unit, s.total_kobo, s.paid_kobo, s.account
               FROM sales s JOIN sale_items si ON si.sale_id = s.id
             JOIN products p ON p.id = si.product_id
               LEFT JOIN customers c ON c.id = s.customer_id
               ORDER BY s.id DESC LIMIT ?""", (limit,)
        ))

    def purchases(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(self.connection.execute(
            """SELECT pu.id, pu.created_at, su.name AS supplier, p.name AS product, pu.quantity,
                      p.unit, pu.total_kobo, pu.paid_kobo, pu.account
               FROM purchases pu JOIN suppliers su ON su.id = pu.supplier_id
               JOIN products p ON p.id = pu.product_id ORDER BY pu.id DESC LIMIT ?""", (limit,)
        ))

    def pos_history(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(self.connection.execute(
            "SELECT * FROM pos_transactions ORDER BY id DESC LIMIT ?", (limit,)
        ))

    def daily_summary(self, report_date: str) -> dict[str, int]:
        try:
            date.fromisoformat(report_date)
        except ValueError:
            raise ValueError("Enter the report date as YYYY-MM-DD.") from None
        day = f"{report_date}%"
        queries = {
            "sales": ("SELECT COALESCE(SUM(total_kobo), 0) FROM sales WHERE created_at LIKE ?", (day,)),
            "sales_received": ("SELECT COALESCE(SUM(paid_kobo), 0) FROM sales WHERE created_at LIKE ?", (day,)),
            "sales_credit": ("SELECT COALESCE(SUM(total_kobo - paid_kobo), 0) FROM sales WHERE created_at LIKE ?", (day,)),
            "customer_repayments": ("SELECT COALESCE(SUM(amount_kobo), 0) FROM customer_payments WHERE created_at LIKE ?", (day,)),
            "purchases": ("SELECT COALESCE(SUM(total_kobo), 0) FROM purchases WHERE created_at LIKE ?", (day,)),
            "supplier_payments": ("SELECT COALESCE(SUM(amount_kobo), 0) FROM supplier_payments WHERE created_at LIKE ?", (day,)),
            "expenses": ("SELECT COALESCE(SUM(amount_kobo), 0) FROM expenses WHERE created_at LIKE ?", (day,)),
            "cogs": ("SELECT COALESCE(SUM(si.cost_total_kobo), 0) FROM sale_items si JOIN sales s ON s.id = si.sale_id WHERE s.created_at LIKE ?", (day,)),
            "pos_fees": ("SELECT COALESCE(SUM(CASE WHEN kind IN ('deposit', 'withdrawal') THEN fee_kobo WHEN kind = 'charge' THEN amount_kobo ELSE 0 END), 0) FROM pos_transactions WHERE created_at LIKE ?", (day,)),
        }
        result = {key: int(self.connection.execute(query, parameters).fetchone()[0]) for key, (query, parameters) in queries.items()}
        result["gross_profit"] = result["sales"] - result["cogs"]
        result["net_profit"] = result["gross_profit"] + result["pos_fees"] - result["expenses"]
        result["receivables"] = sum(self._customer_balance(int(row["id"])) for row in self.customers())
        result["payables"] = sum(self._supplier_balance(int(row["id"])) for row in self.suppliers())
        obligations = self.pos_obligations()
        result["pos_advances"] = obligations["advances"]
        result["customer_funds_held"] = obligations["held_funds"]
        result["stock_value"] = int(self.connection.execute(
            "SELECT COALESCE(SUM(ROUND(stock * unit_cost_kobo)), 0) FROM products"
        ).fetchone()[0])
        result["pos_income_today"] = result["pos_fees"]
        return result


class BusinessApp:
    def __init__(self, root: tk.Tk, database: BusinessDatabase):
        self.root = root
        self.database = database
        self.product_ids: dict[str, int] = {}
        self.customer_ids: dict[str, int] = {}
        self.supplier_ids: dict[str, int] = {}
        self._configure_style()
        self.root.title(APP_TITLE)
        self.root.geometry("1280x820")
        self.root.minsize(1000, 680)
        self.root.configure(bg="#f1f4f2")
        self._build_shell()
        self._build_tabs()
        self.refresh_all()

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure("TFrame", background="#f1f4f2")
        style.configure("Panel.TFrame", background="#ffffff")
        style.configure("TLabel", background="#f1f4f2", foreground="#25322d", font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background="#ffffff", foreground="#25322d", font=("Segoe UI", 10))
        style.configure("Title.TLabel", background="#173c32", foreground="#ffffff", font=("Segoe UI Semibold", 18))
        style.configure("SubTitle.TLabel", background="#173c32", foreground="#c9d8d1", font=("Segoe UI", 10))
        style.configure("Section.TLabel", background="#ffffff", foreground="#173c32", font=("Segoe UI Semibold", 11))
        style.configure("Metric.TLabel", background="#ffffff", foreground="#173c32", font=("Segoe UI Semibold", 17))
        style.configure("TButton", padding=(10, 6), font=("Segoe UI Semibold", 9))
        style.configure("Accent.TButton", background="#c1e15a", foreground="#173c32")
        style.map("Accent.TButton", background=[("active", "#d2ed7b")])
        style.configure("TNotebook", background="#f1f4f2", borderwidth=0)
        style.configure("TNotebook.Tab", padding=(12, 8), font=("Segoe UI Semibold", 9))
        style.configure("Treeview", rowheight=27, font=("Segoe UI", 9), background="#ffffff", fieldbackground="#ffffff")
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9), background="#e6ede8", foreground="#173c32")
        style.configure("TLabelframe", background="#ffffff", bordercolor="#d8e2dc")
        style.configure("TLabelframe.Label", background="#ffffff", foreground="#173c32", font=("Segoe UI Semibold", 10))

    def _build_shell(self) -> None:
        header = tk.Frame(self.root, bg="#173c32", padx=22, pady=14)
        header.pack(fill="x")
        brand = tk.Frame(header, bg="#173c32")
        brand.pack(side="left", fill="x", expand=True)
        ttk.Label(brand, text="AL-HUSNAH", style="Title.TLabel").pack(anchor="w")
        ttk.Label(brand, text="Business Management System  ·  Frozen Foods  /  Snacks  /  POS", style="SubTitle.TLabel").pack(anchor="w", pady=(2, 0))
        self.date_label = tk.Label(header, text=date.today().strftime("%A, %d %B %Y"), bg="#173c32", fg="#ffffff", font=("Segoe UI", 10))
        self.date_label.pack(side="right", padx=(10, 0))
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=16, pady=(12, 6))
        self.status = tk.StringVar(value="Sample business records are ready.")
        footer = tk.Label(self.root, textvariable=self.status, anchor="w", bg="#e7ede9", fg="#53645c", padx=16, pady=7, font=("Segoe UI", 9))
        footer.pack(fill="x", side="bottom")

    def _build_tabs(self) -> None:
        self.tabs: dict[str, ttk.Frame] = {}
        for title in ("Overview", "Inventory", "Purchases", "Sales", "Customer Debts", "POS Desk", "Reports"):
            frame = ttk.Frame(self.notebook, padding=14)
            self.notebook.add(frame, text=title)
            self.tabs[title] = frame
        self._build_dashboard()
        self._build_inventory()
        self._build_purchases()
        self._build_sales()
        self._build_debts()
        self._build_pos()
        self._build_reports()

    def _field(self, parent: ttk.Frame, label: str, variable: tk.StringVar | None = None, width: int = 18, values: tuple[str, ...] | None = None) -> ttk.Widget:
        field = ttk.Frame(parent, style="Panel.TFrame")
        ttk.Label(field, text=label, style="Panel.TLabel").pack(anchor="w", pady=(0, 4))
        if values is None:
            widget = ttk.Entry(field, textvariable=variable, width=width)
        else:
            widget = ttk.Combobox(field, textvariable=variable, values=values, width=width, state="readonly")
        widget.pack(fill="x")
        field.pack(side="left", padx=(0, 10), pady=4, anchor="n")
        return widget

    def _button(self, parent: ttk.Frame, text: str, command, style: str = "Accent.TButton") -> ttk.Button:
        button = ttk.Button(parent, text=text, command=command, style=style)
        button.pack(side="left", padx=(2, 8), pady=(21, 4))
        return button

    def _tree(self, parent: ttk.Frame, columns: tuple[str, ...], headings: tuple[str, ...], widths: tuple[int, ...], height: int = 10) -> ttk.Treeview:
        wrapper = ttk.Frame(parent, style="Panel.TFrame")
        wrapper.pack(fill="both", expand=True, pady=(8, 0))
        tree = ttk.Treeview(wrapper, columns=columns, show="headings", height=height)
        for column, heading, width in zip(columns, headings, widths):
            tree.heading(column, text=heading)
            tree.column(column, width=width, minwidth=70, anchor="w", stretch=True)
        vertical = ttk.Scrollbar(wrapper, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=vertical.set)
        tree.pack(side="left", fill="both", expand=True)
        vertical.pack(side="right", fill="y")
        return tree

    def _metric(self, parent: ttk.Frame, title: str, key: str) -> None:
        card = tk.Frame(parent, bg="#ffffff", padx=16, pady=13, highlightbackground="#d8e2dc", highlightthickness=1)
        card.pack(side="left", fill="both", expand=True, padx=(0, 10))
        tk.Label(card, text=title.upper(), bg="#ffffff", fg="#60736a", font=("Segoe UI Semibold", 8)).pack(anchor="w")
        value = ttk.Label(card, text="₦0.00", style="Metric.TLabel")
        value.pack(anchor="w", pady=(6, 0))
        self.metric_labels[key] = value

    def _build_dashboard(self) -> None:
        frame = self.tabs["Overview"]
        self.metric_labels: dict[str, ttk.Label] = {}
        metrics = ttk.Frame(frame)
        metrics.pack(fill="x", pady=(0, 12))
        for title, key in (("Sales today", "sales"), ("Purchases today", "purchases"), ("Gross profit", "gross_profit"), ("POS charges", "pos_fees")):
            self._metric(metrics, title, key)
        accounts = ttk.LabelFrame(frame, text="Current business account balances", padding=12)
        accounts.pack(fill="x", pady=(0, 12))
        self.account_summary = tk.StringVar()
        ttk.Label(accounts, textvariable=self.account_summary, style="Panel.TLabel", font=("Segoe UI Semibold", 10)).pack(anchor="w")
        stock = ttk.LabelFrame(frame, text="Stock on hand", padding=10)
        stock.pack(fill="both", expand=True)
        self.dashboard_stock = self._tree(stock, ("product", "category", "stock", "cost", "price"), ("Product", "Category", "Available", "Unit cost", "Selling price"), (260, 145, 110, 125, 125), 11)

    def _build_inventory(self) -> None:
        frame = self.tabs["Inventory"]
        form = ttk.LabelFrame(frame, text="Add a product", padding=12)
        form.pack(fill="x")
        self.product_name = tk.StringVar()
        self.product_category = tk.StringVar(value=CATEGORIES[0])
        self.product_unit = tk.StringVar(value="Carton")
        self.product_price = tk.StringVar()
        self._field(form, "Product name", self.product_name, 23)
        self._field(form, "Category", self.product_category, values=CATEGORIES)
        self._field(form, "Unit (KG, carton, piece)", self.product_unit, 17)
        self._field(form, "Selling price (₦ / unit)", self.product_price)
        self._button(form, "Add product", self._add_product)
        self.inventory_tree = self._tree(frame, ("product", "category", "stock", "unit", "cost", "price", "value"), ("Product", "Category", "Stock", "Unit", "Average cost", "Selling price", "Stock value"), (230, 135, 85, 75, 120, 120, 130), 15)

    def _build_purchases(self) -> None:
        frame = self.tabs["Purchases"]
        form = ttk.LabelFrame(frame, text="Record stock received", padding=12)
        form.pack(fill="x")
        self.purchase_product = tk.StringVar()
        self.purchase_quantity = tk.StringVar()
        self.purchase_cost = tk.StringVar()
        self.purchase_supplier = tk.StringVar(value="Sample Frozen Foods Supplier")
        self.purchase_paid = tk.StringVar()
        self.purchase_account = tk.StringVar(value="Cash")
        self.purchase_product_combo = self._field(form, "Product", self.purchase_product, 24, values=())
        self._field(form, "Quantity", self.purchase_quantity)
        self._field(form, "Cost (₦ / unit)", self.purchase_cost)
        self._field(form, "Supplier", self.purchase_supplier, 23)
        self._field(form, "Paid now (₦)", self.purchase_paid)
        self._field(form, "Paid from", self.purchase_account, values=ACCOUNTS)
        self._button(form, "Save purchase", self._record_purchase)
        pay = ttk.LabelFrame(frame, text="Pay a supplier balance", padding=12)
        pay.pack(fill="x", pady=(10, 0))
        self.supplier_choice = tk.StringVar()
        self.supplier_payment = tk.StringVar()
        self.supplier_account = tk.StringVar(value="Cash")
        self.supplier_combo = self._field(pay, "Supplier", self.supplier_choice, 30, values=())
        self._field(pay, "Payment (₦)", self.supplier_payment)
        self._field(pay, "Paid from", self.supplier_account, values=ACCOUNTS)
        self._button(pay, "Record payment", self._pay_supplier)
        history = ttk.LabelFrame(frame, text="Recent purchases", padding=10)
        history.pack(fill="both", expand=True, pady=(10, 0))
        self.purchase_tree = self._tree(history, ("date", "supplier", "product", "qty", "total", "paid", "account"), ("Date", "Supplier", "Product", "Quantity", "Total", "Paid", "Account"), (145, 190, 185, 90, 110, 110, 100), 8)

    def _build_sales(self) -> None:
        frame = self.tabs["Sales"]
        form = ttk.LabelFrame(frame, text="Record a sale", padding=12)
        form.pack(fill="x")
        self.sale_product = tk.StringVar()
        self.sale_quantity = tk.StringVar()
        self.sale_price = tk.StringVar()
        self.sale_paid = tk.StringVar()
        self.sale_customer = tk.StringVar()
        self.sale_account = tk.StringVar(value="Cash")
        self.sale_product_combo = self._field(form, "Product", self.sale_product, 24, values=())
        self.sale_product_combo.bind("<<ComboboxSelected>>", self._sale_product_selected)
        self._field(form, "Quantity", self.sale_quantity)
        self._field(form, "Price (₦ / unit)", self.sale_price)
        self._field(form, "Received now (₦)", self.sale_paid)
        self.sale_customer_combo = self._field(form, "Customer (required for credit)", self.sale_customer, 28, values=())
        self._field(form, "Received into", self.sale_account, values=ACCOUNTS)
        self._button(form, "Complete sale", self._record_sale)
        history = ttk.LabelFrame(frame, text="Recent sales", padding=10)
        history.pack(fill="both", expand=True, pady=(10, 0))
        self.sales_tree = self._tree(history, ("date", "customer", "product", "qty", "total", "received", "account"), ("Date", "Customer", "Product", "Quantity", "Total", "Received", "Account"), (145, 170, 185, 90, 110, 110, 100), 13)

    def _build_debts(self) -> None:
        frame = self.tabs["Customer Debts"]
        customer_form = ttk.LabelFrame(frame, text="Add a customer", padding=12)
        customer_form.pack(fill="x")
        self.new_customer_name = tk.StringVar()
        self.new_customer_phone = tk.StringVar()
        self._field(customer_form, "Customer name", self.new_customer_name, 28)
        self._field(customer_form, "Phone (optional)", self.new_customer_phone, 20)
        self._button(customer_form, "Add customer", self._add_customer)
        payment_form = ttk.LabelFrame(frame, text="Record debt repayment", padding=12)
        payment_form.pack(fill="x", pady=(10, 0))
        self.debt_customer = tk.StringVar()
        self.debt_amount = tk.StringVar()
        self.debt_account = tk.StringVar(value="Cash")
        self.debt_customer_combo = self._field(payment_form, "Customer", self.debt_customer, 30, values=())
        self._field(payment_form, "Amount received (₦)", self.debt_amount)
        self._field(payment_form, "Received into", self.debt_account, values=ACCOUNTS)
        self._button(payment_form, "Save repayment", self._pay_customer)
        debts = ttk.LabelFrame(frame, text="Outstanding customer balances", padding=10)
        debts.pack(fill="both", expand=True, pady=(10, 0))
        self.debt_tree = self._tree(debts, ("customer", "phone", "balance"), ("Customer", "Phone", "Amount owed"), (320, 180, 160), 12)

    def _build_pos(self) -> None:
        frame = self.tabs["POS Desk"]
        self.pos_account_summary = tk.StringVar()
        self.pos_obligation_summary = tk.StringVar()
        balances = ttk.LabelFrame(frame, text="Account balances", padding=12)
        balances.pack(fill="x", pady=(0, 10))
        ttk.Label(balances, textvariable=self.pos_account_summary, style="Panel.TLabel", font=("Segoe UI Semibold", 10)).pack(anchor="w")
        ttk.Label(balances, textvariable=self.pos_obligation_summary, style="Panel.TLabel").pack(anchor="w", pady=(7, 0))
        form = ttk.LabelFrame(frame, text="Record POS, account or customer-money activity", padding=12)
        form.pack(fill="x")
        self.pos_type = tk.StringVar(value="Cash deposit")
        self.pos_amount = tk.StringVar()
        self.pos_fee = tk.StringVar(value="0")
        self.pos_account = tk.StringVar(value="OPay")
        self.pos_target = tk.StringVar(value="Cash")
        self.pos_customer = tk.StringVar()
        self.pos_note = tk.StringVar()
        self._field(form, "Transaction", self.pos_type, 29, values=tuple(POS_TYPES))
        self._field(form, "Amount / actual balance (₦)", self.pos_amount)
        self._field(form, "POS charge (₦)", self.pos_fee)
        self._field(form, "Wallet / account", self.pos_account, values=ACCOUNTS)
        self._field(form, "Transfer destination", self.pos_target, values=ACCOUNTS)
        self._field(form, "Customer (advances / held funds)", self.pos_customer, 29)
        self._field(form, "Note", self.pos_note, 25)
        self._button(form, "Save POS entry", self._record_pos)
        self.pos_type.trace_add("write", self._pos_type_changed)
        history = ttk.LabelFrame(frame, text="Recent POS and account activity", padding=10)
        history.pack(fill="both", expand=True, pady=(10, 0))
        self.pos_tree = self._tree(history, ("date", "type", "account", "amount", "fee", "customer", "note"), ("Date", "Activity", "Account", "Amount / change", "Charge", "Customer", "Note"), (140, 180, 105, 130, 100, 160, 240), 10)

    def _build_reports(self) -> None:
        frame = self.tabs["Reports"]
        report_form = ttk.LabelFrame(frame, text="Daily business summary", padding=12)
        report_form.pack(fill="x")
        self.report_date = tk.StringVar(value=date.today().isoformat())
        self._field(report_form, "Business date (YYYY-MM-DD)", self.report_date, 22)
        self._button(report_form, "Generate report", self._refresh_report)
        self.report_tree = self._tree(frame, ("metric", "value"), ("Measure", "Value"), (330, 210), 11)
        expense = ttk.LabelFrame(frame, text="Record an operating expense", padding=12)
        expense.pack(fill="x", pady=(10, 0))
        self.expense_description = tk.StringVar()
        self.expense_amount = tk.StringVar()
        self.expense_account = tk.StringVar(value="Cash")
        self._field(expense, "Description", self.expense_description, 30)
        self._field(expense, "Amount (₦)", self.expense_amount)
        self._field(expense, "Paid from", self.expense_account, values=ACCOUNTS)
        self._button(expense, "Save expense", self._record_expense)

    def _selected_id(self, value: str, mapping: dict[str, int], label: str) -> int:
        if value not in mapping:
            raise ValueError(f"Choose a {label} from the list.")
        return mapping[value]

    def _perform(self, operation, success: str) -> None:
        try:
            operation()
            self.status.set(success)
            self.refresh_all()
        except (ValueError, sqlite3.IntegrityError, sqlite3.OperationalError) as error:
            messagebox.showerror("Transaction not saved", str(error), parent=self.root)

    def _add_product(self) -> None:
        def save() -> None:
            self.database.add_product(self.product_name.get(), self.product_category.get(), self.product_unit.get(), parse_money_kobo(self.product_price.get()))
            self.product_name.set("")
            self.product_price.set("")
        self._perform(save, "Product added to inventory.")

    def _add_customer(self) -> None:
        def save() -> None:
            self.database.add_customer(self.new_customer_name.get(), self.new_customer_phone.get())
            self.new_customer_name.set("")
            self.new_customer_phone.set("")
        self._perform(save, "Customer added.")

    def _record_purchase(self) -> None:
        def save() -> None:
            product_id = self._selected_id(self.purchase_product.get(), self.product_ids, "product")
            self.database.record_purchase(product_id, self.purchase_quantity.get(), parse_money_kobo(self.purchase_cost.get()), self.purchase_supplier.get(), parse_money_kobo(self.purchase_paid.get() or "0"), self.purchase_account.get())
            self.purchase_quantity.set("")
            self.purchase_cost.set("")
            self.purchase_paid.set("")
        self._perform(save, "Purchase saved and stock updated.")

    def _pay_supplier(self) -> None:
        def save() -> None:
            supplier_id = self._selected_id(self.supplier_choice.get(), self.supplier_ids, "supplier")
            self.database.pay_supplier_bill(supplier_id, parse_money_kobo(self.supplier_payment.get()), self.supplier_account.get())
            self.supplier_payment.set("")
        self._perform(save, "Supplier payment recorded.")

    def _sale_product_selected(self, _event=None) -> None:
        product_id = self.product_ids.get(self.sale_product.get())
        if product_id is not None:
            product = next((item for item in self.database.products() if item["id"] == product_id), None)
            if product:
                self.sale_price.set(f"{Decimal(product['sale_price_kobo']) / 100:.2f}")

    def _record_sale(self) -> None:
        def save() -> None:
            product_id = self._selected_id(self.sale_product.get(), self.product_ids, "product")
            customer_id = self.customer_ids.get(self.sale_customer.get())
            self.database.record_sale(product_id, self.sale_quantity.get(), parse_money_kobo(self.sale_price.get()), parse_money_kobo(self.sale_paid.get() or "0"), self.sale_account.get(), customer_id)
            self.sale_quantity.set("")
            self.sale_paid.set("")
        self._perform(save, "Sale saved and inventory updated.")

    def _pay_customer(self) -> None:
        def save() -> None:
            customer_id = self._selected_id(self.debt_customer.get(), self.customer_ids, "customer")
            self.database.pay_customer_debt(customer_id, parse_money_kobo(self.debt_amount.get()), self.debt_account.get())
            self.debt_amount.set("")
        self._perform(save, "Customer repayment recorded.")

    def _pos_type_changed(self, *_args) -> None:
        is_reconcile = POS_TYPES.get(self.pos_type.get()) == "reconciliation"
        self.pos_fee.set("0")
        if is_reconcile:
            self.pos_fee.set("0")

    def _record_pos(self) -> None:
        def save() -> None:
            kind = POS_TYPES[self.pos_type.get()]
            amount = parse_money_kobo(self.pos_amount.get())
            if kind == "reconciliation":
                self.database.reconcile_account(self.pos_account.get(), amount, self.pos_note.get())
            else:
                fee = parse_money_kobo(self.pos_fee.get() or "0")
                self.database.record_pos_transaction(kind, amount, fee, self.pos_account.get(), self.pos_target.get(), self.pos_customer.get(), self.pos_note.get())
            self.pos_amount.set("")
            self.pos_fee.set("0")
            self.pos_note.set("")
        self._perform(save, "POS or account activity saved.")

    def _record_expense(self) -> None:
        def save() -> None:
            self.database.record_expense(self.expense_description.get(), parse_money_kobo(self.expense_amount.get()), self.expense_account.get())
            self.expense_description.set("")
            self.expense_amount.set("")
        self._perform(save, "Expense recorded.")

    def _fill_tree(self, tree: ttk.Treeview, rows: list[tuple]) -> None:
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            tree.insert("", "end", values=row)

    def _refresh_references(self) -> None:
        products = self.database.products()
        self.product_ids = {f"{row['name']}  ·  {row['unit']}": int(row["id"]) for row in products}
        product_choices = tuple(self.product_ids)
        for combo, variable in ((self.purchase_product_combo, self.purchase_product), (self.sale_product_combo, self.sale_product)):
            combo.configure(values=product_choices)
            if variable.get() not in self.product_ids and product_choices:
                variable.set(product_choices[0])
        customers = self.database.customers()
        self.customer_ids = {row["name"]: int(row["id"]) for row in customers}
        customer_choices = tuple(self.customer_ids)
        for combo in (self.sale_customer_combo, self.debt_customer_combo):
            combo.configure(values=customer_choices)
        if self.sale_customer.get() not in self.customer_ids:
            self.sale_customer.set("")
        if self.sale_product.get() in self.product_ids:
            self._sale_product_selected()
        if self.debt_customer.get() not in self.customer_ids and customer_choices:
            self.debt_customer.set(customer_choices[0])
        suppliers = self.database.suppliers()
        self.supplier_ids = {row["name"]: int(row["id"]) for row in suppliers}
        self.supplier_combo.configure(values=tuple(self.supplier_ids))
        if self.supplier_choice.get() not in self.supplier_ids and self.supplier_ids:
            self.supplier_choice.set(next(iter(self.supplier_ids)))

    def _refresh_inventory(self) -> None:
        rows = self.database.products()
        self._fill_tree(self.inventory_tree, [
            (row["name"], row["category"], format_quantity(row["stock"]), row["unit"], format_money(row["unit_cost_kobo"]), format_money(row["sale_price_kobo"]), format_money(round(row["stock"] * row["unit_cost_kobo"])))
            for row in rows
        ])
        self._fill_tree(self.dashboard_stock, [
            (row["name"], row["category"], f"{format_quantity(row['stock'])} {row['unit']}", format_money(row["unit_cost_kobo"]), format_money(row["sale_price_kobo"]))
            for row in rows
        ])

    def _refresh_purchases(self) -> None:
        rows = self.database.purchases()
        self._fill_tree(self.purchase_tree, [
            (row["created_at"], row["supplier"], row["product"], f"{format_quantity(row['quantity'])} {row['unit']}", format_money(row["total_kobo"]), format_money(row["paid_kobo"]), row["account"])
            for row in rows
        ])

    def _refresh_sales(self) -> None:
        rows = self.database.sales()
        self._fill_tree(self.sales_tree, [
            (row["created_at"], row["customer"], row["product"], f"{format_quantity(row['quantity'])} {row['unit']}", format_money(row["total_kobo"]), format_money(row["paid_kobo"]), row["account"])
            for row in rows
        ])

    def _refresh_debts(self) -> None:
        rows = self.database.customer_balances()
        self._fill_tree(self.debt_tree, [(row["name"], row["phone"] or "", format_money(row["balance"])) for row in rows])

    def _refresh_pos(self) -> None:
        balances = self.database.account_balances()
        summary = "     ·     ".join(f"{row['name']}: {format_money(row['balance_kobo'])}" for row in balances)
        self.pos_account_summary.set(summary)
        obligations = self.database.pos_obligations()
        self.pos_obligation_summary.set(
            f"POS advances outstanding: {format_money(obligations['advances'])}"
            f"     ·     Customer funds held: {format_money(obligations['held_funds'])}"
        )
        rows = self.database.pos_history()
        labels = {value: key for key, value in POS_TYPES.items()}
        self._fill_tree(self.pos_tree, [
            (row["created_at"], labels.get(row["kind"], row["kind"]), row["account"] + (f" → {row['transfer_to']}" if row["transfer_to"] else ""), format_money(row["amount_kobo"]), format_money(row["fee_kobo"]), row["customer_name"] or "", row["note"])
            for row in rows
        ])

    def _refresh_report(self) -> None:
        summary = self.database.daily_summary(self.report_date.get().strip())
        report_rows = [
            ("Sales recorded", format_money(summary["sales"])),
            ("Payments received with sales", format_money(summary["sales_received"])),
            ("Credit created by sales", format_money(summary["sales_credit"])),
            ("Customer debt repayments", format_money(summary["customer_repayments"])),
            ("Purchases received", format_money(summary["purchases"])),
            ("Payments to suppliers", format_money(summary["supplier_payments"])),
            ("Cost of goods sold", format_money(summary["cogs"])),
            ("Gross profit on sales", format_money(summary["gross_profit"])),
            ("POS charges earned", format_money(summary["pos_fees"])),
            ("Operating expenses", format_money(summary["expenses"])),
            ("Net operating result", format_money(summary["net_profit"])),
            ("Customer receivables (current)", format_money(summary["receivables"])),
            ("Supplier payables (current)", format_money(summary["payables"])),
            ("POS advances outstanding (current)", format_money(summary["pos_advances"])),
            ("Customer funds held (current)", format_money(summary["customer_funds_held"])),
            ("Inventory value at average cost", format_money(summary["stock_value"])),
        ]
        self._fill_tree(self.report_tree, report_rows)

    def refresh_all(self) -> None:
        self._refresh_references()
        self._refresh_inventory()
        self._refresh_purchases()
        self._refresh_sales()
        self._refresh_debts()
        self._refresh_pos()
        summary = self.database.daily_summary(date.today().isoformat())
        for key in ("sales", "purchases", "gross_profit", "pos_fees"):
            self.metric_labels[key].configure(text=format_money(summary[key]))
        account_text = "     ·     ".join(f"{row['name']}: {format_money(row['balance_kobo'])}" for row in self.database.account_balances())
        self.account_summary.set(account_text)
        self._refresh_report()


def main() -> None:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite database file path")
    parser.add_argument("--no-demo", action="store_true", help="Do not seed sample records in a new database")
    args = parser.parse_args()
    database = BusinessDatabase(args.db, seed_demo=not args.no_demo)
    root = tk.Tk()
    app = BusinessApp(root, database)

    def close_app() -> None:
        database.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close_app)
    root.mainloop()


if __name__ == "__main__":
    main()