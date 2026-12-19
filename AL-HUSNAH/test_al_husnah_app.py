import unittest

from al_husnah_app import BusinessDatabase, format_money


class BusinessDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.database = BusinessDatabase(":memory:", seed_demo=False)
        self.product_id = self.database.add_product("Frozen Chicken", "Frozen Foods", "Carton", 25_000_00)
        self.customer_id = self.database.add_customer("Amina Customer")
        self.database.reconcile_account("Cash", 500_000_00, "Test opening balance")
        self.database.record_purchase(self.product_id, "4", 18_000_00, "Test Supplier", 40_000_00, "Cash")

    def tearDown(self):
        self.database.close()

    def test_sale_updates_stock_and_tracks_credit_separately(self):
        self.database.record_sale(self.product_id, "1.5", 25_000_00, 20_000_00, "Cash", self.customer_id)

        product = self.database.products()[0]
        self.assertAlmostEqual(product["stock"], 2.5)
        self.assertEqual(self.database.customer_balances()[0]["balance"], 17_500_00)
        balances = {row["name"]: row["balance_kobo"] for row in self.database.account_balances()}
        self.assertEqual(balances["Cash"], 48_000_000)
        report = self.database.daily_summary(__import__("datetime").date.today().isoformat())
        self.assertEqual(report["sales"], 37_500_00)
        self.assertEqual(report["sales_received"], 20_000_00)
        self.assertEqual(report["sales_credit"], 17_500_00)

    def test_overselling_rolls_back_without_creating_a_sale(self):
        before_balance = {row["name"]: row["balance_kobo"] for row in self.database.account_balances()}
        with self.assertRaisesRegex(ValueError, "Insufficient stock"):
            self.database.record_sale(self.product_id, "9", 25_000_00, 10_000_00, "Cash", self.customer_id)

        self.assertEqual(len(self.database.sales()), 0)
        self.assertAlmostEqual(self.database.products()[0]["stock"], 4.0)
        self.assertEqual({row["name"]: row["balance_kobo"] for row in self.database.account_balances()}, before_balance)

    def test_debt_repayment_is_limited_and_increases_account_balance(self):
        self.database.record_sale(self.product_id, "1", 25_000_00, 0, "Cash", self.customer_id)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.database.pay_customer_debt(self.customer_id, 26_000_00, "Cash")

        self.database.pay_customer_debt(self.customer_id, 10_000_00, "Cash")
        self.assertEqual(self.database.customer_balances()[0]["balance"], 15_000_00)
        balances = {row["name"]: row["balance_kobo"] for row in self.database.account_balances()}
        self.assertEqual(balances["Cash"], 47_000_000)

    def test_pos_transfer_is_neutral_and_customer_money_is_not_income(self):
        self.database.record_pos_transaction("transfer", 5_000_00, account="Cash", transfer_to="OPay")
        balances = {row["name"]: row["balance_kobo"] for row in self.database.account_balances()}
        self.assertEqual(balances["Cash"], 45_500_000)
        self.assertEqual(balances["OPay"], 5_000_00)

        self.database.record_pos_transaction("funds_received", 12_000_00, account="OPay", customer_name="Bola")
        self.database.record_pos_transaction("advance_out", 3_000_00, account="Cash", customer_name="Bola")
        self.database.record_pos_transaction("charge", 250_00, account="Cash")
        with self.assertRaisesRegex(ValueError, "exceeds"):
            self.database.record_pos_transaction("funds_returned", 13_000_00, account="OPay", customer_name="Bola")

        today = self.database.daily_summary(__import__("datetime").date.today().isoformat())
        self.assertEqual(today["pos_fees"], 250_00)
        self.assertEqual(self.database._pos_customer_balance("Bola", "funds_received", "funds_returned"), 12_000_00)
        self.assertEqual(self.database._pos_customer_balance("Bola", "advance_out", "advance_repayment"), 3_000_00)
        self.assertEqual(self.database.pos_obligations(), {"advances": 3_000_00, "held_funds": 12_000_00})

    def test_money_conversion_uses_kobo(self):
        self.assertEqual(format_money(123_456), "₦1,234.56")


if __name__ == "__main__":
    unittest.main()