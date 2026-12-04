"""Comprobantes contables: reembolsos y envío a emisión."""
import base64
import re
import secrets
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.addons.erpec_fiscal_native import xades
from odoo.addons.erpec_fiscal_native.engine import generate
from odoo.addons.erpec_fiscal_native import liquidacion_engine, notacredito_engine, notadebito_engine
from .models import NATIVE_MOVE_TYPES, _INTERNAL


class Reimbursement(models.Model):
    _name = 'erpec.fiscal.reimbursement'
    _description = 'Comprobante de sustento de reembolso (factura de reembolso)'
    _check_company_auto = True
    _order = 'id'

    move_id = fields.Many2one('account.move', required=True, ondelete='cascade', check_company=True, domain=[('move_type', '=', 'out_invoice')], string='Asiento contable')
    company_id = fields.Many2one(related='move_id.company_id', store=True, index=True, string='Empresa')
    provider_type = fields.Selection([('04', 'RUC'), ('05', 'Cédula'), ('06', 'Pasaporte'), ('08', 'Identificación del exterior')],
                                     string='Tipo de identificación del proveedor', required=True, default='04')
    provider_vat = fields.Char('Identificación del proveedor', required=True)
    provider_kind = fields.Selection([('01', 'Persona natural'), ('02', 'Sociedad')], string='Tipo de proveedor', required=True, default='02')
    country_code = fields.Char('País de pago (código)', size=3, default='593', required=True)
    doc_type = fields.Selection([('01', 'Factura'), ('02', 'Nota o boleta de venta'), ('03', 'Liquidación de compra'),
                                 ('08', 'Boletos de espectáculos públicos'), ('09', 'Tiquetes de máquinas registradoras'), ('12', 'Documentos de instituciones financieras')],
                                string='Tipo de comprobante', required=True, default='01')
    doc_number = fields.Char('Número del comprobante (001-001-000000001)', required=True)
    doc_date = fields.Date('Fecha de emisión', required=True)
    authorization = fields.Char('Número de autorización (10 a 49 dígitos)', required=True)
    base_amount = fields.Monetary('Base imponible', required=True, currency_field='currency_id')
    tax_kind = fields.Selection([('vat15', 'IVA 15%'), ('zero', 'IVA 0%'), ('no_object', 'No objeto de IVA'), ('exempt', 'Exento de IVA')],
                                string='Impuesto del comprobante', required=True, default='vat15')
    tax_amount = fields.Monetary('IVA', compute='_compute_tax_amount', store=True, currency_field='currency_id')
    currency_id = fields.Many2one(related='move_id.currency_id', string='Moneda')

    @api.depends('base_amount', 'tax_kind', 'currency_id')
    def _compute_tax_amount(self):
        for line in self:
            line.tax_amount = line.currency_id.round(line.base_amount * 0.15) if line.tax_kind == 'vat15' and line.currency_id else 0.0

    @api.constrains('base_amount', 'doc_number', 'authorization', 'provider_vat')
    def _check_values(self):
        for line in self:
            if line.base_amount <= 0:
                raise ValidationError('La base del comprobante de reembolso debe ser positiva.')
            if not re.fullmatch(r'[0-9]{3}-[0-9]{3}-[0-9]{9}', line.doc_number or ''):
                raise ValidationError('El número del comprobante requiere el formato 001-001-000000001.')
            if not re.fullmatch(r'[0-9]{10,49}', line.authorization or ''):
                raise ValidationError('La autorización del comprobante requiere de 10 a 49 dígitos.')

    def _check_editable(self):
        self.mapped('move_id')._check_fiscal_mutation()

    @api.model_create_multi
    def create(self, values_list):
        records = super().create(values_list)
        records._check_editable()
        return records

    def write(self, values):
        self._check_editable()
        if values.get('move_id'):
            self.env['account.move'].browse(values['move_id'])._check_fiscal_mutation()
        return super().write(values)

    def unlink(self):
        self._check_editable()
        return super().unlink()

    def _engine_data(self):
        self.ensure_one()
        rate_code, rate = {'vat15': ('4', 15), 'zero': ('0', 0), 'no_object': ('6', 0), 'exempt': ('7', 0)}[self.tax_kind]
        return {'provider_type': self.provider_type, 'provider_vat': self.provider_vat, 'provider_kind': self.provider_kind,
                'country': self.country_code, 'doc_type': self.doc_type, 'doc_number': self.doc_number, 'doc_date': str(self.doc_date),
                'authorization': self.authorization,
                'taxes': [{'rate_code': rate_code, 'rate': rate, 'base': self.base_amount, 'amount': self.tax_amount}]}


class Move(models.Model):
    _inherit = 'account.move'

    ec_sri_reimbursement_ids = fields.One2many('erpec.fiscal.reimbursement', 'move_id', string='Sustentos de reembolso (SRI)', copy=False)

    ec_fiscal_emission_ids = fields.One2many('erpec.fiscal.emission', 'move_id', string='Emisiones nativas SRI', copy=False)
    ec_sri_status = fields.Char(string='Estado SRI', compute='_compute_ec_sri_status')

    @api.depends('ec_fiscal_emission_ids.state', 'state', 'move_type')
    def _compute_ec_sri_status(self):
        for move in self:
            emission = move.ec_fiscal_emission_ids[:1]
            if not emission:
                move.ec_sri_status = 'Sin emitir'
            elif emission.state == 'authorized':
                move.ec_sri_status = 'Autorizado'
            elif emission.state in ('rejected', 'returned', 'blocked'):
                move.ec_sri_status = 'Rechazado'
            else:
                move.ec_sri_status = 'Pendiente'

    def action_view_sri_emission(self):
        self.ensure_one()
        if self.ec_fiscal_emission_ids:
            return {
                'name': 'Emisión SRI',
                'type': 'ir.actions.act_window',
                'res_model': 'erpec.fiscal.emission',
                'res_id': self.ec_fiscal_emission_ids[0].id,
                'view_mode': 'form',
            }
        return {
            'name': 'Emisiones SRI',
            'type': 'ir.actions.act_window',
            'res_model': 'erpec.fiscal.emission',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
        }

    def _has_native_fiscal_emissions(self):
        self.check_access('read')
        return bool(self.sudo().ec_fiscal_emission_ids)

    def _check_user_emission_point(self):
        """Un usuario con puntos permitidos solo opera comprobantes de venta de esos puntos."""
        if self.env.su:
            return
        allowed = self.env.user.sudo().ec_allowed_point_ids
        if not allowed:
            return
        for move in self:
            point = move.journal_id.ec_point_id
            if move.move_type in ('out_invoice', 'out_refund') and point and point not in allowed:
                raise ValidationError('Tu usuario no está autorizado para emitir con el punto %s-%s (%s). Puntos permitidos: %s.' % (
                    point.establishment, point.emission, point.name, ', '.join('%s-%s' % (p.establishment, p.emission) for p in allowed)))

    def _post(self, soft=True):
        self._check_user_emission_point()
        return super()._post(soft=soft)

    def _gather_native_common(self, allow_special_vat=False):
        data = super()._gather_native_common(allow_special_vat=allow_special_vat)
        data.update(ambiente=self.journal_id.ec_sri_ambiente or '1',
                    establishment_address=self.journal_id.ec_point_id.establishment_address or False)
        return data

    def _gather_native_data(self):
        data = self._gather_native_common(allow_special_vat=True)
        data['payment'] = self.ec_fiscal_payment_code
        data['reimbursements'] = [line._engine_data() for line in self.ec_sri_reimbursement_ids]
        return data

    def _gather_native_credit_note_data(self):
        self.ensure_one()
        original = self.reversed_entry_id
        if not original or original.move_type != 'out_invoice':
            raise ValidationError('La nota de crédito debe generarse desde "Añadir nota de crédito" sobre la factura que modifica.')
        if not original.l10n_latam_document_number or original.l10n_latam_document_type_id.code != '01':
            raise ValidationError('La factura modificada debe tener secuencial asignado y ser de tipo Factura (código 01).')
        data = self._gather_native_common()
        data['modified_type'] = '01'
        data['modified_number'] = original.l10n_latam_document_number
        data['modified_date'] = str(original.invoice_date)
        data['reason'] = (self.ref or self.narration or 'Nota de crédito').strip()[:300]
        return data

    ec_is_liquidation = fields.Boolean(compute='_compute_ec_is_liquidation', string='Es liquidación de compra')

    @api.depends('move_type', 'l10n_latam_document_type_id')
    def _compute_ec_is_liquidation(self):
        for move in self:
            move.ec_is_liquidation = move.move_type == 'in_invoice' and move.l10n_latam_document_type_id.code == '03'

    def _gather_native_liquidation_data(self):
        self.ensure_one()
        data = self._gather_native_common()
        data['provider_type'] = data.pop('buyer_type')
        data['provider_vat'] = data.pop('buyer_vat')
        data['provider_name'] = data.pop('buyer_name')
        data['provider_address'] = data.pop('buyer_address')
        data['payment'] = self.ec_fiscal_payment_code
        return data

    def action_native_emit_liquidation(self):
        """Liquidación de compra (codDoc 03): la emite el comprador a un proveedor que no factura. El número
        sale del consecutivo del punto de emisión del diario (por ambiente) y se asigna antes de contabilizar."""
        self.ensure_one()
        self.check_access('write')
        self._lock_fiscal_source()
        self.invalidate_recordset()
        if self.sudo().ec_fiscal_job_ids:
            raise ValidationError('Este comprobante ya está asignado al Facturador externo.')
        if not self.ec_is_liquidation or self.state == 'cancel' or self.currency_id.name != 'USD' or self.company_id.country_id.code != 'EC':
            raise ValidationError('Se requiere una factura de proveedor con tipo documental Liquidación de compra (03), en USD, de una empresa de Ecuador.')
        if self.ec_fiscal_emission_ids:
            return {'type': 'ir.actions.act_window', 'res_model': 'erpec.fiscal.emission',
                    'res_id': self.ec_fiscal_emission_ids[0].id, 'view_mode': 'form'}
        certificate = self.env['erpec.fiscal.certificate'].search([('company_id', '=', self.company_id.id)], limit=1)
        if not certificate or not certificate.verified:
            raise ValidationError('Configura y verifica primero el certificado de firma electrónica de esta empresa.')
        self.company_id._check_regime_supported()
        point = self.journal_id.ec_point_id
        if not point:
            raise ValidationError('Asigna un punto de emisión SRI al diario de compras que emite liquidaciones.')
        self.journal_id._sri_check_ambiente()
        if not self.l10n_latam_document_number:
            if self.state != 'draft':
                raise ValidationError('La liquidación contabilizada requiere su número; emítela desde el borrador para que se asigne el consecutivo.')
            self.l10n_latam_document_number = point._next_sequence('liquidation')
        elif not self.l10n_latam_document_number.startswith('%s-%s-' % (point.establishment, point.emission)):
            raise ValidationError('El número no corresponde al establecimiento y punto de emisión del diario (%s-%s).' % (point.establishment, point.emission))
        if self.state == 'draft':
            self.action_post()
        data = self._gather_native_liquidation_data()
        data['numeric'] = str(secrets.randbelow(10**8)).zfill(8)
        data['info_adicional'] = self.company_id._ec_info_adicional()
        try:
            access_key, xml_unsigned = liquidacion_engine.generate(data)
            xml_signed = xades.sign(xml_unsigned, *certificate._signing_material(), self.company_id.vat)
        except ValueError as error:
            raise ValidationError(str(error)) from error
        emission = self.env['erpec.fiscal.emission'].with_context(_fiscal_sri_internal=_INTERNAL).create({
            'move_id': self.id, 'access_key': access_key, 'ambiente': data['ambiente'],
            'xml_unsigned': base64.b64encode(xml_unsigned), 'xml_signed': base64.b64encode(xml_signed),
            'state': 'signed', 'message': 'Firmada. Despacho solicitado al confirmar la transacción; revisa la demora y el estado de la cola.'})
        return {'type': 'ir.actions.act_window', 'res_model': 'erpec.fiscal.emission', 'res_id': emission.id, 'view_mode': 'form'}

    def _gather_native_debit_note_data(self):
        self.ensure_one()
        original = self.debit_origin_id
        if not original or original.move_type != 'out_invoice':
            raise ValidationError('La nota de débito debe generarse desde "Añadir nota de débito" sobre la factura que modifica.')
        if not original.l10n_latam_document_number or original.l10n_latam_document_type_id.code != '01':
            raise ValidationError('La factura modificada debe tener secuencial asignado y ser de tipo Factura (código 01).')
        if self.l10n_latam_document_type_id.code != '05':
            raise ValidationError('La nota de débito debe tener el tipo documental Nota de débito (código 05).')
        data = self._gather_native_common()
        data['modified_type'] = '01'
        data['modified_number'] = original.l10n_latam_document_number
        data['modified_date'] = str(original.invoice_date)
        data['payment'] = self.ec_fiscal_payment_code
        return data

    def action_native_emit(self):
        self.ensure_one()
        self.check_access('write')
        self._lock_fiscal_source()
        self.invalidate_recordset()
        self._check_user_emission_point()
        if self.state != 'posted' or self.move_type not in NATIVE_MOVE_TYPES or self.currency_id.name != 'USD' or self.company_id.country_id.code != 'EC':
            raise ValidationError('Se requiere una factura, nota de crédito o nota de débito de venta contabilizada en USD de una empresa de Ecuador.')
        if self.sudo().ec_fiscal_job_ids:
            raise ValidationError('Este comprobante ya está asignado al Facturador externo; conserva su autoridad y trazabilidad.')
        if self.ec_fiscal_emission_ids:
            return {'type': 'ir.actions.act_window', 'res_model': 'erpec.fiscal.emission',
                    'res_id': self.ec_fiscal_emission_ids[0].id, 'view_mode': 'form'}
        certificate = self.env['erpec.fiscal.certificate'].search([('company_id', '=', self.company_id.id)], limit=1)
        if not certificate or not certificate.verified:
            raise ValidationError('Configura y verifica primero el certificado de firma electrónica de esta empresa.')
        self.company_id._check_regime_supported()
        self.journal_id._sri_check_ambiente()
        point = self.journal_id.ec_point_id
        if point and not (self.l10n_latam_document_number or '').startswith('%s-%s-' % (point.establishment, point.emission)):
            raise ValidationError('El número del comprobante no corresponde al establecimiento y punto de emisión del diario (%s-%s).' % (point.establishment, point.emission))
        is_credit_note = self.move_type == 'out_refund'
        is_debit_note = self.move_type == 'out_invoice' and bool(self.debit_origin_id)
        if is_credit_note:
            data, engine_module = self._gather_native_credit_note_data(), notacredito_engine
        elif is_debit_note:
            data, engine_module = self._gather_native_debit_note_data(), notadebito_engine
        else:
            data, engine_module = self._gather_native_data(), None
        numeric_code = str(secrets.randbelow(10**8)).zfill(8)
        data['numeric'] = numeric_code
        data['info_adicional'] = self.company_id._ec_info_adicional()
        try:
            access_key, xml_unsigned = (engine_module.generate(data) if engine_module else generate(data))
        except ValueError as error:
            raise ValidationError(str(error)) from error
        p12_bytes, password = certificate._signing_material()
        try:
            xml_signed = xades.sign(xml_unsigned, p12_bytes, password, self.company_id.vat)
        except ValueError as error:
            raise ValidationError('No se pudo firmar: ' + str(error)) from error
        emission = self.env['erpec.fiscal.emission'].with_context(_fiscal_sri_internal=_INTERNAL).create({
            'move_id': self.id, 'access_key': access_key, 'ambiente': data['ambiente'],
            'xml_unsigned': base64.b64encode(xml_unsigned), 'xml_signed': base64.b64encode(xml_signed),
            'state': 'signed', 'message': 'Firmada. Despacho solicitado al confirmar la transacción; revisa la demora y el estado de la cola.',
        })
        return {'type': 'ir.actions.act_window', 'res_model': 'erpec.fiscal.emission', 'res_id': emission.id, 'view_mode': 'form'}
