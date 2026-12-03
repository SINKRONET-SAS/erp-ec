{
    'name': 'ERP EC · Integración de cobros externos',
    'version': '18.0.1.2.1',
    'license': 'Other proprietary',
    'author': 'SINKRONET S.A.S.',
    'summary': 'Registra venta, factura y cobranza de un checkout cerrado en otra aplicación.',
    'depends': ['erpec_base', 'erpec_entitlements', 'erpec_fiscal_sri', 'sale'],
    'data': ['security/ir.model.access.csv', 'security/rules.xml', 'views.xml'],
    'installable': True,
}
