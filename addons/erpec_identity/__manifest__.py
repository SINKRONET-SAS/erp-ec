{
    'name': 'ERP EC — Identidad y créditos',
    'version': '18.0.1.0.0',
    'summary': 'Marca propia en acceso, portal y correos; créditos y licencias visibles; sin ofertas de pago externas.',
    'license': 'Other proprietary',
    'author': 'SINKRONET S.A.S.',
    'depends': ['erpec_workspace', 'portal', 'auth_signup', 'mail', 'digest', 'web'],
    'data': ['views/pages.xml', 'views/branding.xml', 'data/identity.xml'],
    'assets': {'web.assets_backend': ['erpec_identity/static/src/user_menu.js']},
    'installable': True,
}
