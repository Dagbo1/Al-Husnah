# AL-HUSNAH Business Management System

A small desktop prototype for frozen foods, snacks and POS operations. It uses Python's built-in Tkinter and SQLite modules; no third-party packages are required.

## Run

On Windows, open a terminal in this folder and run:

```powershell
python al_husnah_app.py
```

The first launch creates `al_husnah.db` beside the application and loads clearly named sample products, customers, purchases, sales and POS activity. Existing databases are retained on later launches. Use `python al_husnah_app.py --db path\to\business.db` to select another database, or add `--no-demo` to start a blank database.

## Demonstration

1. Review today's totals and account balances on **Overview**.
2. Record a purchase on **Purchases** and confirm the stock quantity changes on **Inventory**.
3. Record a sale on **Sales**. A sale with an unpaid balance requires a customer; stock is checked and deducted as part of the same SQLite transaction.
4. Record repayment on **Customer Debts** and see the receivable reduce.
5. Record a transfer, POS transaction, advance, held customer funds or balance reconciliation on **POS Desk**.
6. Generate a date-specific summary on **Reports** and record operating expenses there.

Money is stored as integer kobo. POS account transfers are not income, customer-held funds are not revenue, and POS advances are tracked separately from sales receivables. Daily gross profit uses the cost snapshot saved with each sale; net operating result adds POS charges and subtracts recorded operating expenses.

## Tests

```powershell
python -m unittest -v
```