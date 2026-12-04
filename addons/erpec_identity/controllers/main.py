from odoo import http
from odoo.addons.web.controllers.database import Database
from odoo.addons.web.controllers.webmanifest import WebManifest
from odoo.http import request
from odoo.tools import config

# Debe coincidir con upstream.json (lo comprueba una prueba): es el código fuente del núcleo que se entrega.
CORE_COMMIT = 'b1fd3a9eee5d575848ac649d2f5103537d8de7a4'
BRAND_COLOR = '#18384a'


class ErpecWebManifest(WebManifest):
    """La aplicación instalable usa los iconos y colores del producto."""

    def _get_webmanifest(self):
        manifest = super()._get_webmanifest()
        manifest.update(background_color=BRAND_COLOR, theme_color=BRAND_COLOR, icons=[
            {'src': '/erpec_identity/static/img/icon-%s.png' % size, 'sizes': size, 'type': 'image/png'}
            for size in ('192x192', '512x512')])
        return manifest


class ErpecDatabase(Database):
    """Con el listado de bases desactivado no se muestra la pantalla de administración del núcleo."""

    @http.route()
    def selector(self, **kw):
        if not config['list_db']:
            return request.redirect('/web/login')
        return super().selector(**kw)

    @http.route()
    def manager(self, **kw):
        if not config['list_db']:
            return request.redirect('/web/login')
        return super().manager(**kw)


class ErpecLicenses(http.Controller):

    # website=True: con sitio web instalado la página recibe su contexto; sin él no tiene efecto.
    @http.route('/erpec/licencias', type='http', auth='public', methods=['GET'], website=True, sitemap=False)
    def licenses(self, **kwargs):
        return request.render('erpec_identity.licenses_page', {
            'core_commit': CORE_COMMIT,
            'core_source': 'https://github.com/odoo/odoo/tree/%s' % CORE_COMMIT,
        })
