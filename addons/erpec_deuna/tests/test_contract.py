"""Contrato DEUNA Negocios: funciones puras, sin base de datos ni red."""
from odoo.exceptions import ValidationError
from odoo.tests.common import BaseCase

from odoo.addons.erpec_deuna.models import contract

REFERENCE = 'SK0123456789ABCDEF'


class TestContract(BaseCase):
    def test_cents_is_exact_and_rejects_extra_decimals(self):
        self.assertEqual(contract.cents('12.34'), 1234)
        self.assertEqual(contract.cents(0.1), 10)
        for bad in ('1.234', -1, 'abc', float('nan'), None):
            with self.assertRaises(ValidationError):
                contract.cents(bad)

    def test_payment_request_matches_the_documented_fields(self):
        payload = contract.payment_request(REFERENCE, 1250, 'SK ERP contrato 7', 'POS-1', callback_url='https://x.ec/r')
        self.assertEqual(payload, {'pointOfSale': 'POS-1', 'qrType': 'dynamic', 'amount': 12.5, 'detail': 'SK ERP contrato 7',
                                   'internalTransactionReference': REFERENCE, 'format': '0', 'callbackUrl': 'https://x.ec/r'})
        self.assertLess(len(payload['internalTransactionReference']), 20)
        self.assertNotIn('expiredTime', payload)

    def test_payment_request_rejects_invalid_input(self):
        cases = [dict(reference='corta'), dict(reference='SK' + 'G' * 16), dict(amount_cents=0), dict(amount_cents=-5),
                 dict(amount_cents=contract.MAX_AMOUNT_CENTS + 1), dict(amount_cents=True), dict(detail=''), dict(detail='x' * 51),
                 dict(point_of_sale=' '), dict(expiry_minutes=721), dict(expiry_minutes=-1)]
        for override in cases:
            arguments = dict(reference=REFERENCE, amount_cents=100, detail='SK ERP', point_of_sale='POS-1')
            arguments.update(override)
            with self.assertRaises(ValidationError, msg=str(override)):
                contract.payment_request(**arguments)

    def test_expiry_is_optional_and_bounded(self):
        payload = contract.payment_request(REFERENCE, 100, 'SK ERP', 'POS-1', expiry_minutes=30)
        self.assertEqual(payload['expiredTime'], 30)

    def test_info_request_uses_the_literal_contract_field(self):
        self.assertEqual(contract.payment_info_request(REFERENCE), {'idTransacionReference': REFERENCE, 'idType': '1'})
        with self.assertRaises(ValidationError):
            contract.payment_info_request('x')

    def test_response_requires_status_one_https_link_and_transaction(self):
        link, transaction = contract.parse_payment_response({'status': '1', 'deeplink': 'https://deuna.example/pay/abc', 'transactionId': 99})
        self.assertEqual((link, transaction), ('https://deuna.example/pay/abc', '99'))
        for bad in ({'status': '0', 'deeplink': 'https://a.ec/x', 'transactionId': 'T'},
                    {'status': '1', 'deeplink': 'http://a.ec/x', 'transactionId': 'T'},
                    {'status': '1', 'deeplink': 'javascript:alert(1)', 'transactionId': 'T'},
                    {'status': '1', 'deeplink': 'https://user:pw@a.ec/x', 'transactionId': 'T'},
                    {'status': '1', 'deeplink': 'https://a.ec/x'},
                    {'status': '1', 'deeplink': 'https://a.ec/x', 'transactionId': ''},
                    {'status': '1', 'deeplink': 'https://a.ec/x', 'transactionId': True},
                    {'status': '1', 'deeplink': 'https://a.ec/' + 'x' * 2000, 'transactionId': 'T'}, [], None):
            with self.assertRaises(ValidationError, msg=str(bad)[:60]):
                contract.parse_payment_response(bad)

    def info(self, **values):
        data = {'status': 'SUCCESS', 'internalTransactionReference': REFERENCE, 'amount': 12.5, 'currency': 'USD',
                'posId': 'POS-1', 'transactionId': 'TX-1', 'payerName': 'No debe leerse'}
        data.update(values)
        return data

    def test_info_success_returns_transaction_id(self):
        self.assertEqual(contract.evaluate_payment_info(self.info(), REFERENCE, 1250, 'POS-1', 'TX-1'), 'TX-1')
        self.assertEqual(contract.evaluate_payment_info(self.info(amount='12.50'), REFERENCE, 1250, 'POS-1'), 'TX-1')

    def test_info_not_success_is_pending_and_not_a_mismatch(self):
        for status in ('PENDING', 'APPROVED', 'succeeded', '', None):
            with self.assertRaises(contract.PaymentPending, msg=str(status)):
                contract.evaluate_payment_info(self.info(status=status), REFERENCE, 1250, 'POS-1')

    def test_info_mismatches_never_approve(self):
        cases = {'internalTransactionReference': 'SK0000000000000000', 'amount': 12.51, 'currency': 'EUR', 'posId': 'OTRO-POS',
                 'transactionId': 'OTRA-TX'}
        for key, value in cases.items():
            with self.assertRaises(contract.PaymentMismatch, msg=key):
                contract.evaluate_payment_info(self.info(**{key: value}), REFERENCE, 1250, 'POS-1', 'TX-1')
        for bad_amount in (True, None, 'abc', 12.345, -12.5):
            with self.assertRaises(contract.PaymentMismatch, msg=str(bad_amount)):
                contract.evaluate_payment_info(self.info(amount=bad_amount), REFERENCE, 1250, 'POS-1')
        with self.assertRaises(contract.PaymentMismatch):
            contract.evaluate_payment_info(self.info(), REFERENCE, 1250, '')
        with self.assertRaises(ValidationError):
            contract.evaluate_payment_info('no es dict', REFERENCE, 1250, 'POS-1')
