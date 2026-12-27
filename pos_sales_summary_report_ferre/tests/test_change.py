from types import SimpleNamespace

from odoo.tests.common import TransactionCase


def payment(amount, cash=True, change=False):
    return SimpleNamespace(
        amount=amount,
        payment_method_id=SimpleNamespace(is_cash_count=cash),
        is_change=change,
    )


class TestSalesSummaryChange(TransactionCase):
    def setUp(self):
        super().setUp()
        self.report = self.env["report.pos_sales_summary_report_ferre.report_pos_sales_summary"]

    def test_change_in_both_payment_sources(self):
        payments = [payment(-40, change=True), payment(1300)]
        order = SimpleNamespace(payment_ids=payments)
        self.assertEqual(self.report._split_payments(order), (1260, 0))
        self.assertEqual(self.report._split_payments(order, payments), (1260, 0))
        self.assertEqual(self.report._split_payments(order, []), (0, 0))

    def test_mixed_payment(self):
        payments = [payment(100), payment(20, cash=False), payment(-10, change=True)]
        self.assertEqual(self.report._split_payments(None, payments), (90, 20))

    def test_refunds_are_not_change(self):
        payments = [payment(-30), payment(-40, cash=False)]
        self.assertEqual(self.report._split_payments(None, payments), (0, 0))
