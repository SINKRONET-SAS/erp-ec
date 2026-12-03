"""Registro contable de un checkout externo: cliente, venta, factura, cobranza y, aparte, la emisión fiscal.

Cada solicitud produce a lo sumo una venta, una factura y un cobro, todo o nada. Lo que no se puede registrar sin
suponer datos queda detenido con su motivo y la siguiente acción. El estado fiscal no se guarda: se deriva de la
emisión real.
"""
import logging
from decimal import Decimal
from urllib.parse import quote

from psycopg2 import errors as pg_errors
from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.addons.erpec_base.money import cents
from odoo.addons.erpec_entitlements.models import denied
from odoo.addons.erpec_fiscal_native.engine import PAYMENT_CODES as NATIVE_PAYMENT_CODES
from .contract import BASE_PATH

_logger = logging.getLogger(__name__)

TIMEZONE = 'America/Guayaquil'
# Conflictos de concurrencia: no son un motivo de bloqueo; Odoo repite la petición completa.
CONCURRENCY_ERRORS = (pg_errors.SerializationFailure, pg_errors.DeadlockDetected, pg_errors.LockNotAvailable)
IDENTIFICATION_XMLID = {'04': 'l10n_ec.ec_ruc', '05': 'l10n_ec.ec_dni', '06': 'l10n_ec.ec_passport'}
# Alcance del motor de emisión propio: ampliarlo exige ampliar el contrato fiscal, no suponer valores.
NATIVE_BUYERS = ('04', '05')
NATIVE_RATES = {0: 'zero_vat', 15: 'vat15'}
FISCAL_STATES = [('received', 'Registrada, sin emisión solicitada'), ('blocked', 'Requiere revisión'),
                 ('invoice_requested', 'Emisión en curso'), ('invoice_authorized', 'Autorizada'),
                 ('invoice_rejected', 'No autorizada')]
EMISSION_STATES = {'draft': 'invoice_requested', 'signed': 'invoice_requested', 'sent': 'invoice_requested',
                   'waiting': 'invoice_requested', 'authorized': 'invoice_authorized', 'rejected': 'invoice_rejected',
                   'returned': 'invoice_rejected', 'blocked': 'blocked'}
JOB_STATES = {'queued': 'invoice_requested', 'waiting': 'invoice_requested', 'retry': 'invoice_requested',
              'authorized': 'invoice_authorized', 'rejected': 'invoice_rejected', 'blocked': 'blocked'}
EXTERNAL_BLOCK = ('El comprobante de esta factura lo emitió el sistema de origen: el ERP no lo emite, no lo envía al '
                  'Facturador ni lo corrige con un comprobante propio.')


class Order(models.Model):
    _inherit = 'erpec.checkout.order'

    partner_id = fields.Many2one('res.partner', string='Cliente', readonly=True, ondelete='restrict')
    sale_id = fields.Many2one('sale.order', string='Orden de venta', readonly=True, ondelete='restrict')
    move_id = fields.Many2one('account.move', string='Factura', readonly=True, ondelete='restrict', index=True)
    collection_id = fields.Many2one('account.payment', string='Cobro', readonly=True, ondelete='restrict')
    issue_date = fields.Date('Fecha de la factura', readonly=True)
    paid_on = fields.Date('Fecha del cobro', readonly=True)
    external_number = fields.Char('Número del comprobante externo', readonly=True)
    external_access_key = fields.Char('Clave de acceso externa', readonly=True)
    fiscal_state = fields.Selection(FISCAL_STATES, string='Estado informado', compute='_compute_fiscal', compute_sudo=True)
    fiscal_number = fields.Char('Número del comprobante', compute='_compute_fiscal', compute_sudo=True)
    fiscal_access_key = fields.Char('Clave de acceso', compute='_compute_fiscal', compute_sudo=True)
    fiscal_message = fields.Text('Situación del comprobante', compute='_compute_fiscal', compute_sudo=True)

    @api.depends('state', 'message', 'fiscal_authority', 'move_id.state', 'move_id.l10n_latam_document_number',
                 'move_id.ec_fiscal_emission_ids.state', 'move_id.ec_fiscal_job_ids.state')
    def _compute_fiscal(self):
        for order in self:
            order.fiscal_state, order.fiscal_number, order.fiscal_access_key, order.fiscal_message = order._fiscal_summary()

    def _fiscal_summary(self):
        """(estado del contrato, número, clave de acceso, mensaje). Una emisión en cola no es una autorización."""
        self.ensure_one()
        if self.state != 'completed':
            return self.state, False, False, self.message
        if self.fiscal_authority == 'external':
            return ('received', self.external_number, self.external_access_key,
                    'Venta y cobro registrados. El comprobante lo emitió el sistema de origen; el ERP no verifica su autorización.')
        move = self.move_id
        emission = move.ec_fiscal_emission_ids[:1]
        job = move.ec_fiscal_job_ids[:1]
        if emission:
            state, key = EMISSION_STATES[emission.state], emission.access_key
        elif job:
            state, key = JOB_STATES[job.state], job.access_key
        else:
            return ('received', move.l10n_latam_document_number, False,
                    self.message or 'Venta y cobro registrados; la emisión del comprobante aún no se solicitó.')
        messages = {'invoice_requested': 'Emisión solicitada; todavía no está autorizada.',
                    'invoice_authorized': 'Comprobante autorizado en pruebas.' if (key or '')[23:24] == '1' else 'Comprobante autorizado.',
                    'invoice_rejected': 'El comprobante no fue autorizado. Revísalo en el ERP; la venta y el cobro siguen registrados.',
                    'blocked': 'La emisión requiere revisión en el ERP; la venta y el cobro siguen registrados.'}
        return state, move.l10n_latam_document_number or (job.number if job else False), key, messages[state]

    # --- Registro ---------------------------------------------------------------------------------------------------

    def _worker(self):
        """Entorno de registro: usuario administrador, limitado a la empresa de la aplicación y en hora de Ecuador."""
        self.ensure_one()
        company = self.sudo().company_id
        admin = self.sudo().env.ref('base.user_admin')
        env = self.env(user=admin.id, su=True, context={'allowed_company_ids': [company.id], 'tz': TIMEZONE,
                                                         'lang': admin.lang, 'no_reset_password': True})
        return self.with_env(env)

    def _process(self):
        """Registra las solicitudes pendientes. Es idempotente: una solicitud completada no vuelve a registrarse."""
        for record in self:
            self.env.cr.execute('SELECT id FROM erpec_checkout_order WHERE id=%s FOR UPDATE', [record.id])
            record.invalidate_recordset()
            order = record._worker()
            if order.state == 'completed':
                continue
            try:
                with self.env.cr.savepoint():
                    order._book()
            except CONCURRENCY_ERRORS:
                raise
            except (UserError, ValidationError, AccessError) as error:
                order._block(str(error))
            except Exception as error:
                _logger.error('Checkout no registrado code=CHECKOUT_ERROR statusCode=500 correlationId=%s userId=%s exceptionType=%s',
                              order.correlation_id, self.env.uid, type(error).__name__)
                order._block('Error interno al registrar. Busca la correlación %s en el registro del servidor.' % order.correlation_id)
            else:
                if order.app_id.auto_emit and order.fiscal_authority == 'erp':
                    order._auto_emit()
            record.invalidate_recordset()
        return True

    def _block(self, reason):
        self._update({'state': 'blocked', 'message': '%s\nCorrige el motivo y reprocesa; no se registró venta ni cobro.' % reason})
        _logger.warning('Checkout detenido code=CHECKOUT_BLOCKED statusCode=422 correlationId=%s userId=%s',
                        self.correlation_id, self.env.uid)

    def _book(self):
        """Cliente, venta, factura y cobro. `_register` es un atributo reservado del ORM: no usar ese nombre."""
        self.ensure_one()
        app = self.app_id
        company = app.company_id
        pending = app._missing()
        if pending:
            raise ValidationError('La aplicación no está lista: %s' % pending[0])
        if company.currency_id.name != 'USD':
            raise ValidationError('La empresa debe llevar su contabilidad en USD.')
        data = self._data()
        authority = app.fiscal_authority
        external = data['external_document']
        if authority == 'external' and not external:
            raise ValidationError('La aplicación declara comprobante del origen: envía externalDocument con número y clave de acceso.')
        if authority == 'erp' and external:
            raise ValidationError('La aplicación declara que emite el ERP y la solicitud trae un comprobante del origen: '
                                  'un comprobante tiene una sola autoridad fiscal.')
        if external:
            duplicate = self.search([('company_id', '=', company.id), ('state', '=', 'completed'), ('id', '!=', self.id),
                                     ('external_access_key', '=', external['access_key'])], limit=1)
            if duplicate:
                raise ValidationError('El comprobante externo ya está registrado con la referencia %s.' % duplicate.reference)
        gateway = app.gateway_ids.filtered(lambda row: row.code == self.gateway)
        if not gateway:
            raise ValidationError('La pasarela «%s» no está registrada en la aplicación. Regístrala con su diario de cobranza.' % self.gateway)
        today = fields.Date.context_today(self)
        issue_date = self._day_in_ecuador(data['issue_date'], today) or today
        paid_on = self._day_in_ecuador(data['collection']['paid_on'], today) or issue_date
        if issue_date > today or paid_on > today:
            raise ValidationError('La fecha de la factura o del cobro es posterior a hoy.')
        if authority == 'erp':
            self._check_native_scope(data)
        partner = self._resolve_partner(data['customer'])
        lines = [self._line_values(item, authority) for item in data['items']]
        sale, move = self._create_invoice(partner, lines, issue_date, data)
        total = cents(round(move.amount_total, 2))
        if total != data['collection']['amount_cents']:
            raise ValidationError('El total calculado por el ERP (%.2f) no coincide con lo cobrado (%.2f). Revisa precios, '
                                  'descuentos y tarifas de impuesto en el origen.' % (total / 100, data['collection']['amount_cents'] / 100))
        move.action_post()
        collection = move._ec_register_collection(gateway.journal_id, data['collection']['amount_cents'] / 100, paid_on,
                                                  '%s %s' % (self.gateway, self.transaction_id))
        self._update({'state': 'completed', 'partner_id': partner.id, 'sale_id': sale.id if sale else False, 'move_id': move.id,
                      'collection_id': collection.id, 'fiscal_authority': authority, 'issue_date': issue_date, 'paid_on': paid_on,
                      'external_number': external['number'] if external else False,
                      'external_access_key': external['access_key'] if external else False,
                      'message': 'Venta y cobro registrados.'})
        _logger.info('Checkout registrado code=CHECKOUT_COMPLETED status=200 correlationId=%s userId=%s app=%s',
                     self.correlation_id, self.env.uid, app.code)

    @api.model
    def _day_in_ecuador(self, value, today):
        """Algunos orígenes fechan en UTC: entre las 19:00 y las 24:00 de Ecuador eso ya es el día siguiente."""
        return today if value and value > today and value == fields.Date.today() else value

    def _check_native_scope(self, data):
        if denied(self.env['erpec.fiscal.emission'], 'create'):
            raise ValidationError('El plan contratado no incluye facturación electrónica.')
        if data['customer']['type'] not in NATIVE_BUYERS:
            raise ValidationError('La emisión del ERP solo admite compradores con RUC o cédula.')
        if data['payment_code'] not in NATIVE_PAYMENT_CODES:
            raise ValidationError('La emisión del ERP admite las formas de pago SRI %s.' % ', '.join(NATIVE_PAYMENT_CODES))
        if self.app_id.company_id.country_id.code != 'EC':
            raise ValidationError('La emisión del ERP requiere una empresa de Ecuador.')

    def _resolve_partner(self, customer):
        """Cliente por identificación dentro de la empresa. Completa solo datos vacíos; nunca sobrescribe."""
        company = self.app_id.company_id
        kind = self.env.ref(IDENTIFICATION_XMLID[customer['type']])
        found = self.env['res.partner'].with_context(active_test=False).search(
            [('vat', '=', customer['identification']), ('parent_id', '=', False), ('company_id', 'in', [company.id, False])])
        active = found.filtered('active')
        if found and not active:
            raise ValidationError('El cliente con identificación %s está archivado. Reactívalo.' % customer['identification'])
        matching = active.filtered(lambda row: row.l10n_latam_identification_type_id == kind)
        if active and not matching:
            raise ValidationError('Existe un cliente con la identificación %s y otro tipo de identificación. Corrige su ficha.'
                                  % customer['identification'])
        matching = matching.filtered(lambda row: row.company_id == company) or matching
        if len(matching) > 1:
            raise ValidationError('Hay varios clientes con la identificación %s. Unifícalos.' % customer['identification'])
        if matching:
            blanks = {name: customer[key] for name, key in (('street', 'address'), ('email', 'email'), ('phone', 'phone'))
                      if customer[key] and not matching[name]}
            if blanks:
                matching.write(blanks)
            return matching
        passport = customer['type'] == '06'
        values = {'name': customer['name'], 'vat': customer['identification'], 'l10n_latam_identification_type_id': kind.id,
                  'company_id': company.id, 'company_type': 'company' if customer['type'] == '04' else 'person',
                  'country_id': False if passport else self.env.ref('base.ec').id,
                  'street': customer['address'], 'email': customer['email'] or False, 'phone': customer['phone'] or False}
        # Un pasaporte no tiene una estructura nacional que validar; RUC y cédula sí se validan.
        return self.env['res.partner'].with_context(no_vat_validation=passport).create(values)

    def _line_values(self, item, authority):
        app = self.app_id
        digits = self.env['decimal.precision']
        quantity, price, discount = item['quantity'], item['unit_price'], item['discount']
        for value, usage, label in ((quantity, 'Product Unit of Measure', 'cantidad'), (price, 'Product Price', 'precio unitario'),
                                    (discount, 'Product Price', 'descuento')):
            places = digits.precision_get(usage)
            if value != round(value, places):
                raise ValidationError('Usa como máximo %d decimales en %s: %s.' % (places, label, item['description']))
        rate = item['vat_rate']
        tax = app.tax_ids.filtered(lambda row: Decimal(str(row.amount)) == rate)
        if len(tax) != 1:
            raise ValidationError('La aplicación no tiene un impuesto de venta para la tarifa %s %%.' % rate)
        if authority == 'erp' and (rate not in NATIVE_RATES or tax.tax_group_id.l10n_ec_type != NATIVE_RATES[int(rate)]):
            raise ValidationError('La emisión del ERP solo admite IVA 0 % y 15 % con su grupo de impuesto ecuatoriano.')
        description, percent = item['description'], Decimal(0)
        if discount:
            percent = discount * 100 / price
            if percent != round(percent, digits.precision_get('Discount')):
                # Sin porcentaje exacto no se redondea el cobro: el descuento se aplica al precio y se declara.
                description = '%s (descuento de %s por unidad aplicado al precio)' % (description, discount)
                price, percent = price - discount, Decimal(0)
        product = app.product_id
        if item['code']:
            match = self.env['product.product'].search(
                [('default_code', '=', item['code']), ('type', '=', 'service'), ('invoice_policy', '=', 'order'),
                 ('sale_ok', '=', True), ('company_id', 'in', [app.company_id.id, False])], limit=2)
            if len(match) == 1:
                product = match
        return {'product_id': product.id, 'name': description, 'quantity': float(quantity), 'price_unit': float(price),
                'discount': float(percent), 'tax': tax}

    def _create_invoice(self, partner, lines, issue_date, data):
        """Orden de venta confirmada y su factura, o factura directa, siempre en borrador y en el diario de la aplicación."""
        app = self.app_id
        origin = '%s %s' % (app.code, self.reference)
        sale = False
        if app.create_sale_order:
            sale = self.env['sale.order'].create({
                'partner_id': partner.id, 'company_id': app.company_id.id, 'journal_id': app.journal_id.id,
                'pricelist_id': False, 'client_order_ref': self.reference, 'origin': origin,
                'order_line': [Command.create({'product_id': line['product_id'], 'name': line['name'],
                                               'product_uom_qty': line['quantity'], 'price_unit': line['price_unit'],
                                               'discount': line['discount'], 'tax_id': [Command.set(line['tax'].ids)]})
                               for line in lines]})
            sale.action_confirm()
            move = sale._create_invoices()
        else:
            move = self.env['account.move'].create({
                'move_type': 'out_invoice', 'partner_id': partner.id, 'company_id': app.company_id.id,
                'journal_id': app.journal_id.id, 'currency_id': self.currency_id.id, 'ref': self.reference,
                'invoice_origin': origin,
                'invoice_line_ids': [Command.create({'product_id': line['product_id'], 'name': line['name'],
                                                     'quantity': line['quantity'], 'price_unit': line['price_unit'],
                                                     'discount': line['discount'], 'tax_ids': [Command.set(line['tax'].ids)]})
                                     for line in lines]})
        if len(move) != 1 or move.move_type != 'out_invoice' or move.journal_id != app.journal_id or move.currency_id != self.currency_id:
            raise ValidationError('La factura no quedó en el diario y la moneda de la aplicación. Revisa la configuración de ventas.')
        values = {'invoice_date': issue_date, 'ec_fiscal_payment_code': data['payment_code']}
        if app.journal_id.l10n_latam_use_documents:
            values['l10n_latam_document_type_id'] = self.env.ref('l10n_ec.ec_dt_01').id
        move.write(values)
        return sale, move

    # --- Respuesta a la aplicación de origen -----------------------------------------------------------------------

    def _authorized_emission(self):
        """Emisión propia autorizada de esta solicitud, o un conjunto vacío."""
        self.ensure_one()
        order = self._worker()
        if order.state != 'completed' or order.fiscal_authority != 'erp':
            return order.env['erpec.fiscal.emission']
        return order.move_id.ec_fiscal_emission_ids.filtered(lambda row: row.state == 'authorized')[:1]

    def _describe(self, repeated=False):
        """Situación de una solicitud con las claves que ya leen SKNOMINA y el Facturador."""
        self.ensure_one()
        order = self._worker()
        state, number, access_key, message = order._fiscal_summary()
        root = '%s%s/checkouts/%s' % (order.env['ir.config_parameter'].get_param('web.base.url', '').rstrip('/'), BASE_PATH,
                                      quote(order.reference, safe=''))
        ride = xml = None
        if state == 'invoice_authorized':
            emission = order._authorized_emission()
            if emission:
                ride = root + '/ride' if emission.ride_pdf else None
                xml = root + '/xml' if emission.xml_authorized else None
            else:
                job = order.move_id.ec_fiscal_job_ids[:1]
                ride, xml = job.ride_url or None, job.xml_url or None
        return {'contractVersion': '1.0', 'source': 'ERP_EC', 'facturadorRequestId': 'ERPEC-%d' % order.id,
                'facturaId': str(order.move_id.id) if order.move_id else None, 'externalReference': order.reference,
                'idempotencyKey': order.idempotency_key, 'estado': state, 'numero': number or None,
                'claveAcceso': access_key or None, 'rideUrl': ride, 'xmlUrl': xml, 'mensaje': message or None,
                'rawStatus': order.state, 'fiscalAuthority': order.fiscal_authority, 'idempotent': repeated,
                'statusUrl': root, 'correlationId': order.correlation_id}

    # --- Emisión ----------------------------------------------------------------------------------------------------

    def _emit(self):
        """Pide la emisión nativa de una factura registrada; no hace nada si ya tiene autoridad en curso."""
        self.ensure_one()
        if self.state != 'completed' or self.fiscal_authority != 'erp':
            raise ValidationError('Solo se emite una solicitud registrada cuya autoridad fiscal es el ERP.')
        move = self.move_id
        if move.ec_fiscal_emission_ids or move.ec_fiscal_job_ids:
            return False
        return move.action_native_emit()

    def _auto_emit(self):
        """La emisión es un paso aparte: si falla, la venta, la factura y el cobro se conservan."""
        try:
            with self.env.cr.savepoint():
                self._emit()
        except CONCURRENCY_ERRORS:
            raise
        except (UserError, ValidationError, AccessError) as error:
            self._update({'message': 'Venta y cobro registrados. La emisión no se solicitó: %s Corrige y usa Emitir.' % error})
            _logger.warning('Emisión no solicitada code=CHECKOUT_EMISSION statusCode=422 correlationId=%s userId=%s',
                            self.correlation_id, self.env.uid)
        except Exception as error:
            self._update({'message': 'Venta y cobro registrados. La emisión no se solicitó por un error interno; correlación: %s'
                                     % self.correlation_id})
            _logger.error('Emisión no solicitada code=CHECKOUT_EMISSION statusCode=500 correlationId=%s userId=%s exceptionType=%s',
                          self.correlation_id, self.env.uid, type(error).__name__)

    def _require_billing(self):
        self.ensure_one()
        self.check_access('read')
        if not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError('Registrar y emitir checkouts requiere permisos de facturación.')

    def action_process(self):
        self._require_billing()
        if self.state == 'completed':
            raise UserError('La solicitud ya registró su venta y cobro.')
        self.sudo()._process()
        return True

    def action_emit(self):
        """Emite desde la bandeja con los permisos de quien opera, igual que desde la factura."""
        self._require_billing()
        if self.state != 'completed' or self.fiscal_authority != 'erp':
            raise UserError('Solo se emite una solicitud registrada cuya autoridad fiscal es el ERP.')
        return self.move_id.action_native_emit()


class Move(models.Model):
    _inherit = 'account.move'

    ec_checkout_order_ids = fields.One2many('erpec.checkout.order', 'move_id', string='Checkouts externos', copy=False)
    ec_checkout_note = fields.Char('Origen externo', compute='_compute_ec_checkout_note', compute_sudo=True)

    @api.depends('ec_checkout_order_ids.fiscal_authority')
    def _compute_ec_checkout_note(self):
        for move in self:
            order = move.ec_checkout_order_ids[:1]
            if not order:
                move.ec_checkout_note = False
                continue
            origin = 'Registrada desde %s, referencia %s.' % (order.app_id.name, order.reference)
            if order.fiscal_authority == 'external':
                origin += ' Comprobante %s emitido por el origen: no lo emitas desde el ERP.' % order.external_number
            move.ec_checkout_note = origin

    def action_open_checkout(self):
        self.ensure_one()
        self.check_access('read')
        order = self.sudo().ec_checkout_order_ids[:1]
        if not order:
            raise UserError('Esta factura no proviene de un checkout externo.')
        return {'type': 'ir.actions.act_window', 'res_model': 'erpec.checkout.order', 'res_id': order.id, 'view_mode': 'form'}

    def _check_checkout_authority(self):
        """Impide una segunda autoridad sobre una factura cuyo comprobante emitió el sistema de origen."""
        targets = self | self.reversed_entry_id | self.debit_origin_id
        if targets and self.env['erpec.checkout.order'].sudo().search_count(
                [('move_id', 'in', targets.ids), ('fiscal_authority', '=', 'external')]):
            raise ValidationError(EXTERNAL_BLOCK)


class Emission(models.Model):
    _inherit = 'erpec.fiscal.emission'

    @api.model_create_multi
    def create(self, values_list):
        self.env['account.move'].browse([row['move_id'] for row in values_list if row.get('move_id')])._check_checkout_authority()
        return super().create(values_list)


class Job(models.Model):
    _inherit = 'erpec.fiscal.job'

    @api.model_create_multi
    def create(self, values_list):
        self.env['account.move'].browse([row['move_id'] for row in values_list if row.get('move_id')])._check_checkout_authority()
        return super().create(values_list)
