"""Contrato de entrada: validaciones, perfiles y huella. Sin base de datos propia ni red."""
from datetime import date

from odoo.tests.common import TransactionCase, tagged

from ..models import contract
from .common import body


@tagged('post_install', '-at_install')
class TestContract(TransactionCase):
    def assert_invalid(self, value, field, profile='checkout'):
        with self.assertRaises(contract.CheckoutError, msg=field) as captured:
            contract.parse(value, profile)
        self.assertEqual((captured.exception.code, captured.exception.status), ('PAYLOAD_INVALID', 422), field)
        self.assertIn(field, str(captured.exception))

    def test_valid_body_is_normalized(self):
        data = contract.parse(body(invoice__issueDate='2026-12-01', collection__paidAt='2026-12-01T15:00:00Z'), 'checkout')
        self.assertEqual(data['reference'], 'PEDIDO-0001')
        self.assertEqual(data['collection']['amount_cents'], 11500)
        self.assertEqual(data['collection']['paid_on'], date(2026, 12, 1))
        self.assertEqual(data['issue_date'], date(2026, 12, 1))
        self.assertFalse(data['external_document'])

    def test_rejects_invalid_values_naming_the_field(self):
        cases = [
            (body(externalReference='con espacios'), 'externalReference'),
            (body(externalReference='con/barra'), 'externalReference'),
            (body(customer__identification='123'), 'customer.identification'),
            (body(customer__identificationType='07'), 'customer.identificationType'),
            (body(customer__address=None), 'customer.address'),
            (body(customer__email='sin-arroba'), 'customer.email'),
            (body(invoice__currency='EUR'), 'invoice.currency'),
            (body(invoice__items=[]), 'invoice.items'),
            (body(invoice__items__0__quantity=0), 'quantity'),
            (body(invoice__items__0__unitPrice=-1), 'unitPrice'),
            (body(invoice__items__0__unitPrice=True), 'unitPrice'),
            (body(invoice__items__0__discount=101), 'discount'),
            (body(invoice__items__0__vatRate=None), 'vatRate'),
            (body(invoice__payments=[]), 'invoice.payments'),
            (body(invoice__payments=[{'method': '20', 'amount': 100}, {'method': '01', 'amount': 15}]), 'invoice.payments'),
            (body(invoice__payments__0__amount=115.001), 'amount'),
            (body(collection=None), 'collection'),
            (body(collection__status='pending'), 'collection.status'),
            (body(collection__amount=100), 'collection.amount'),
            (body(collection__currency='EUR'), 'collection.currency'),
            (body(collection__gateway='Con Espacio'), 'collection.gateway'),
            (body(externalDocument={'number': '1-1-1', 'accessKey': '0' * 49}), 'externalDocument.number'),
            (body(externalDocument={'number': '001-001-000000001', 'accessKey': '0' * 48}), 'externalDocument.accessKey'),
        ]
        for value, field in cases:
            self.assert_invalid(value, field)

    def test_oversized_body_is_rejected(self):
        with self.assertRaises(contract.CheckoutError) as captured:
            contract.parse(body(invoice__metadata={'relleno': 'x' * contract.MAX_BODY_BYTES}), 'checkout')
        self.assertEqual((captured.exception.code, captured.exception.status), ('PAYLOAD_TOO_LARGE', 413))

    def test_compatibility_profile_takes_the_collection_from_metadata(self):
        value = body(collection=None, invoice__metadata={'provider': 'PAYPHONE', 'paymentTransactionId': 57, 'product': 'Plan'})
        data = contract.parse(value, 'snf26r1')
        self.assertEqual((data['collection']['gateway'], data['collection']['transaction_id'], data['collection']['amount_cents']),
                         ('payphone', '57', 11500))
        self.assert_invalid(value, 'collection')
        self.assert_invalid(body(collection=None), 'collection.gateway', 'snf26r1')

    def test_digest_ignores_only_the_issue_date(self):
        first = contract.digest(body(invoice__issueDate='2026-12-01'))
        self.assertEqual(first, contract.digest(body(invoice__issueDate='2026-12-02')))
        self.assertNotEqual(first, contract.digest(body(invoice__items__0__unitPrice=101)))
