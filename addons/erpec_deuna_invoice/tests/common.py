"""Factura sintética y canal DEUNA completo para las pruebas del cobro de facturas."""
from odoo import Command, fields

REQUEST_RESPONSE = {'status': '1', 'deeplink': 'https://deuna.example/pay/abc', 'transactionId': 'TX-FAC-1'}


def bank_journal(env):
    return env['account.journal'].create({'name': 'Banco DEUNA sintético', 'type': 'bank', 'code': 'BDEU'})


def posted_invoice(env, amount=100.0):
    partner = env['res.partner'].create({'name': 'Cliente sintético DEUNA'})
    invoice = env['account.move'].create({
        'move_type': 'out_invoice', 'partner_id': partner.id, 'invoice_date': fields.Date.today(),
        'invoice_line_ids': [Command.create({'name': 'Servicio sintético', 'quantity': 1, 'price_unit': amount, 'tax_ids': []})]})
    invoice.action_post()
    return invoice


def payment_info(payment, point_of_sale, **values):
    data = {'status': 'SUCCESS', 'internalTransactionReference': payment.reference, 'amount': payment.amount,
            'currency': 'USD', 'posId': point_of_sale, 'transactionId': 'TX-FAC-1'}
    data.update(values)
    return data
