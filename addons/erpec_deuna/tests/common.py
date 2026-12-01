"""Datos sintéticos compartidos por las pruebas de DEUNA. Ningún valor es una credencial real."""
from datetime import timedelta

from odoo import fields
from odoo.tests.common import TransactionCase

API_KEY = 'API-KEY-SINTETICA-NO-VALIDA'
API_SECRET = 'API-SECRET-SINTETICO-NO-VALIDO'
WEBHOOK_SECRET = 'webhook-secreto-sintetico-de-prueba-0123456789'
POINT_OF_SALE = 'POS-SINTETICO-0001'
PUBLIC_URL = 'https://pruebas.sinkronet.com.ec'


class DeunaCase(TransactionCase):
    """Entorno administrador, plan, contrato DEUNA y configuración completa pero con el canal apagado."""

    def setUp(self):
        super().setUp()
        self.env = self.env(user=self.env.ref('base.user_admin'), su=False,
                            context=dict(self.env.context, allowed_company_ids=[self.env.company.id], no_reset_password=True))
        self.plan = self.env['erpec.plan'].create({'name': 'Plan ensayo DEUNA', 'code': 'DEUNA-TEST', 'erp': True,
                                                   'terms': 'Ensayo sintético, sin servicio productivo'})

    def provider_values(self, **overrides):
        values = {'company_id': self.env.company.id, 'api_key': API_KEY, 'api_secret': API_SECRET,
                  'webhook_secret': WEBHOOK_SECRET, 'point_of_sale': POINT_OF_SALE, 'public_url': PUBLIC_URL,
                  'sandbox_acknowledged': True, 'webhook_registered': True}
        values.update(overrides)
        return values

    def other_company(self, name='Otra organización'):
        """Crea otra organización y la habilita en el entorno para poder crear sus registros."""
        company = self.env['res.company'].create({'name': name})
        self.env = self.env(context=dict(self.env.context, allowed_company_ids=[self.env.company.id, company.id]))
        return company

    def make_provider(self, **overrides):
        return self.env['erpec.deuna.provider'].create(self.provider_values(**overrides))

    def make_contract(self, name='Ensayo DEUNA'):
        return self.env['erpec.subscription'].create({
            'name': name, 'plan_id': self.plan.id, 'ends_on': fields.Date.today() + timedelta(days=10),
            'billing_owner': 'deuna_test', 'billing_reference': 'DEUNA de pruebas', 'authorization': 'Caso sintético'})
