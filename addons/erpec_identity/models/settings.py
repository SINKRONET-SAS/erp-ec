from odoo import api, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    @api.model
    def _get_view(self, view_id=None, view_type='form', **options):
        """Oculta las opciones que solo ofrecen la edición de pago y los enlaces a documentación externa."""
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type != 'form':
            return arch, view
        for node in arch.xpath('//*[@documentation]'):
            del node.attrib['documentation']
        for widget in arch.xpath("//widget[@name='documentation_link']"):
            widget.set('invisible', '1')
        for field in arch.xpath("//field[@widget='upgrade_boolean']"):
            field.set('invisible', '1')
            for label in arch.xpath("//label[@for=$name]", name=field.get('name')):
                label.set('invisible', '1')
        for setting in arch.xpath("//setting[.//field[@widget='upgrade_boolean']]"):
            if all(field.get('widget') == 'upgrade_boolean' for field in setting.xpath('.//field')):
                setting.set('invisible', '1')
        return arch, view
