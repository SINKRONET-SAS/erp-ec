"""El webhook y el retorno existentes sirven también a los cobros de facturas."""
import json
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.erpec_deuna.models.provider import Provider
from odoo.addons.erpec_deuna.tests.common import API_KEY, API_SECRET, POINT_OF_SALE, PUBLIC_URL, WEBHOOK_SECRET

from ..models.payment import INVOICE_OPERATOR, OPERATOR_KEY
from .common import bank_journal, payment_info, posted_invoice


@tagged('post_install', '-at_install')
class TestInvoiceChargeHttp(HttpCase):
    def test_webhook_confirms_an_invoice_charge_and_the_return_page_links_back(self):
        journal = bank_journal(self.env)
        provider = self.env['erpec.deuna.provider'].sudo().create({
            'company_id': self.env.company.id, 'api_key': API_KEY, 'api_secret': API_SECRET, 'webhook_secret': WEBHOOK_SECRET,
            'point_of_sale': POINT_OF_SALE, 'public_url': PUBLIC_URL, 'sandbox_acknowledged': True,
            'webhook_registered': True, 'enabled': True, 'collection_journal_id': journal.id})
        invoice = posted_invoice(self.env)
        payment = self.env['erpec.deuna.payment'].sudo().with_context(**{OPERATOR_KEY: INVOICE_OPERATOR}).create(
            {'move_id': invoice.id, 'provider_id': provider.id})
        payment._update({'state': 'prepared', 'contract_digest': payment._contract_digest(), 'transaction_id': 'TX-FAC-1',
                         'checkout_url': 'https://deuna.example/pay/abc'})
        with patch.object(Provider, '_request', return_value=payment_info(payment, POINT_OF_SALE)):
            response = self.url_open('/payment/deuna/webhook/' + provider.webhook_key,
                                     data=json.dumps({'status': 'SUCCESS', 'internalTransactionReference': payment.reference}),
                                     headers={'Content-Type': 'application/json', provider.webhook_header: WEBHOOK_SECRET})
        self.assertEqual((response.status_code, response.json()['stage']), (200, 'APPROVED'))
        page = self.url_open('/payment/deuna/return/' + payment.reference)
        self.assertEqual(page.status_code, 200)
        self.assertIn('/my/invoices/%d' % invoice.id, page.text)
        self.assertNotIn('access_token', page.text)
