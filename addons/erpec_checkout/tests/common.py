"""Datos sintéticos de las pruebas de cobros externos. Ningún valor es una credencial ni un dato personal real."""
import base64
import copy
import uuid

from odoo import Command
from odoo.tests.common import TransactionCase

from odoo.addons.erpec_fiscal_native.tests.test_xades import ISSUER_RUC, P12_PASSWORD, _build_certificate

BUYER_RUC = '1790011674001'


def body(reference='PEDIDO-0001', **changes):
    """Cuerpo mínimo del perfil `checkout`: 100 + IVA 15 % cobrados por la pasarela sintética."""
    value = {
        'externalReference': reference,
        'customer': {'identificationType': '04', 'identification': BUYER_RUC, 'legalName': 'Cliente sintético integrado',
                     'address': 'Dirección sintética 123', 'email': 'cliente@example.com', 'phone': '022000000'},
        'invoice': {'currency': 'USD', 'items': [{'code': 'PLAN-A', 'description': 'Plan sintético', 'quantity': 1,
                                                   'unitPrice': 100, 'discount': 0, 'vatRate': 15}],
                    'payments': [{'method': '20', 'amount': 115}]},
        'collection': {'gateway': 'pasarela', 'transactionId': 'TX-' + reference, 'amount': 115, 'currency': 'USD',
                       'status': 'approved'},
    }
    for path, replacement in changes.items():
        target = value
        keys = path.split('__')
        for key in keys[:-1]:
            target = target[int(key) if key.isdigit() else key]
        if replacement is None:
            target.pop(keys[-1], None)
        else:
            target[keys[-1]] = replacement
    return copy.deepcopy(value)


class CheckoutData:
    """Datos de integración reutilizados por las pruebas ORM y HTTP."""

    def prepare_checkout_data(self):
        self.env = self.env(user=self.env.ref('base.user_admin'), su=False,
                            context=dict(self.env.context, allowed_company_ids=[self.env.company.id], no_reset_password=True))
        self.company = self.env.company
        self.apps = self.env['erpec.checkout.app']
        self.orders = self.env['erpec.checkout.order']
        self.bank = self.env['account.journal'].create({'name': 'Cobros integrados sintéticos', 'type': 'bank', 'code': 'BINT'})
        self.sales = self.env['account.journal'].create({'name': 'Ventas integradas sintéticas', 'type': 'sale', 'code': 'VINT',
                                                         'l10n_latam_use_documents': False})
        self.product = self.env['product.product'].create({'name': 'Servicio integrado', 'type': 'service', 'invoice_policy': 'order'})
        self.vat15 = self.make_tax('IVA 15 integrado', 15, 'vat15')
        self.vat0 = self.make_tax('IVA 0 integrado', 0, 'zero_vat')

    def make_tax(self, name, amount, kind):
        group = self.env['account.tax.group'].create({'name': 'Grupo ' + name, 'l10n_ec_type': kind})
        return self.env['account.tax'].create({'name': name, 'amount_type': 'percent', 'amount': amount, 'type_tax_use': 'sale',
                                               'tax_group_id': group.id})

    def app_values(self, **overrides):
        values = {'name': 'Aplicación sintética', 'code': 'app-' + uuid.uuid4().hex[:8], 'fiscal_authority': 'external',
                  'journal_id': self.sales.id, 'product_id': self.product.id,
                  'tax_ids': [Command.set([self.vat15.id, self.vat0.id])],
                  'gateway_ids': [Command.create({'code': 'pasarela', 'journal_id': self.bank.id})]}
        values.update(overrides)
        return values

    def make_app(self, enabled=True, **overrides):
        app = self.apps.create(self.app_values(**overrides))
        token = app._issue_key()
        if enabled:
            app.enabled = True
        return app, token

    def receive(self, app, value=None, key=None):
        value = value or body()
        return self.orders._receive(app, value, key or 'IDEM-' + value['externalReference'], uuid.uuid4().hex)

    def prepare_native(self, emission='009'):
        """Empresa ecuatoriana con punto de emisión y certificado sintético; devuelve su diario de ventas."""
        self.env.user.write({'groups_id': [Command.link(self.env.ref('account.group_account_user').id)]})
        self.company.write({'country_id': self.env.ref('base.ec').id})
        self.company._onchange_country_id()
        self.company.with_context(no_vat_validation=True).write({
            'vat': ISSUER_RUC, 'street': 'Matriz de ensayo', 'ec_native_ordinary': True, 'ec_native_accounting': 'SI'})
        point = self.env['erpec.fiscal.point'].create({
            'establishment': '001', 'establishment_name': 'Matriz', 'establishment_address': 'Av. Principal 123',
            'emission': emission, 'name': 'Caja integraciones'})
        p12, _key, _cert, _now = _build_certificate()
        self.certificate = self.env['erpec.fiscal.certificate'].sudo().create({
            'company_id': self.company.id, 'p12_file': base64.b64encode(p12), 'p12_password': P12_PASSWORD.decode()})
        self.certificate.action_verify()
        return point.journal_ids

    def authorized_response(self, emission):
        """Respuesta sintética de autorización del SRI para una emisión de 100 + IVA 15 %."""
        key = emission.access_key
        xml = ('<factura id="comprobante" version="2.1.0"><infoTributaria><claveAcceso>' + key +
               '</claveAcceso></infoTributaria><infoFactura><importeTotal>115.00</importeTotal>'
               '<totalSinImpuestos>100.00</totalSinImpuestos><totalDescuento>0.00</totalDescuento>'
               '<razonSocialComprador>Cliente sintético integrado</razonSocialComprador>'
               '<identificacionComprador>' + BUYER_RUC + '</identificacionComprador>'
               '<direccionComprador>Dirección sintética 123</direccionComprador><fechaEmision>01/12/2026</fechaEmision>'
               '<propina>0.00</propina><totalConImpuestos/><pagos><pago><formaPago>20</formaPago><total>115.00</total></pago></pagos>'
               '</infoFactura><detalles/></factura>')
        return {'comprobante': xml.encode('utf-8'), 'numero': key, 'fecha': '2026-12-01T10:00:00-05:00'}


class CheckoutCase(CheckoutData, TransactionCase):
    """Empresa con aplicación de autoridad externa completa: la vía que no necesita certificado ni punto de emisión."""

    def setUp(self):
        super().setUp()
        self.prepare_checkout_data()
