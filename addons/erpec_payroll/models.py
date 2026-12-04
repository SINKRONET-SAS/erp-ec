"""Períodos, parámetros versionados y asiento nativo; sin llamadas a SKNOMINA."""
import json
import logging
import uuid
from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError
from .engine import validate_parameters

_logger = logging.getLogger(__name__)
_INTERNAL = object()
CONCEPTS = [('gross','Ingresos brutos'), ('net','Neto por pagar'), ('personal_iess','IESS personal'), ('tax','Renta por pagar'), ('advances','Anticipos'), ('loans','Préstamos'), ('other_deductions','Otros descuentos'), ('employer_iess','IESS patronal'), ('employer_other','Contribución IECE/SECAP'), ('thirteenth','Décimo tercero acumulado'), ('fourteenth','Décimo cuarto acumulado'), ('vacation','Vacaciones'), ('reserve_iess','Fondo de reserva IESS')]
# Campos tipados de erpec.payroll.policy que reemplazan la edición manual del JSON de
# `parameters` (adaptado del patrón de nuevo_nomina: legal_parameter_versions con columnas
# propias en vez de un blob de texto). `parameters` se conserva sin cambios como formato de
# intercambio para engine.calculate()/validate_parameters() y para compatibilidad con
# demo_parameters.py y las pruebas existentes -- ver Policy._apply_parameters_json/_sync_parameters_json.
STRUCTURED_PARAMETER_FIELDS = ['minimum_salary', 'monthly_hours', 'personal_rate', 'employer_rate',
    'employer_other_rate', 'reserve_rate', 'reserve_months', 'thirteenth_rate', 'fourteenth_rate',
    'vacation_rate', 'expense_limit', 'rebate_rate', 'overtime_50', 'overtime_100', 'night_rate']


def manager(env):
    if not env.su and not env.user.has_group('erpec_payroll.group_payroll_manager'):
        raise AccessError('Se requiere el permiso de responsable de nómina.')


class Policy(models.Model):
    _name = 'erpec.payroll.policy'
    _description = 'Versión de parámetros y autoridad de nómina'
    _inherit = ['mail.thread']
    name = fields.Char('Versión', required=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, string='Empresa')
    year = fields.Integer('Año', required=True)
    authority = fields.Selection([('native','ERP EC nativo'), ('sknomina','SKNOMINA externo')], required=True, default='native', string='Autoridad del cálculo')
    authorization = fields.Text('Decisión y alcance de migración', required=True)
    parameters = fields.Text('Configuración técnica revisada')
    parameter_summary = fields.Text('Valores aplicados',compute='_compute_parameter_summary')

    minimum_salary = fields.Float('Salario básico unificado (SBU)')
    monthly_hours = fields.Float('Divisor salarial (horas/mes)')
    personal_rate = fields.Float('Aporte IESS personal')
    employer_rate = fields.Float('Aporte IESS patronal')
    employer_other_rate = fields.Float('Contribución IECE/SECAP')
    reserve_rate = fields.Float('Fondo de reserva (tasa)')
    reserve_months = fields.Integer('Meses de espera del fondo de reserva')
    thirteenth_rate = fields.Float('Décimo tercero (fracción anual)')
    fourteenth_rate = fields.Float('Décimo cuarto (fracción anual)')
    vacation_rate = fields.Float('Vacaciones (fracción anual)')
    expense_limit = fields.Float('Límite de gastos personales sin cargas (USD)')
    rebate_rate = fields.Float('Rebaja por gastos personales (tasa)')
    overtime_50 = fields.Float('Recargo hora suplementaria (50%)')
    overtime_100 = fields.Float('Recargo hora extraordinaria (100%)')
    night_rate = fields.Float('Recargo nocturno')
    tax_bracket_ids = fields.One2many('erpec.payroll.tax.bracket', 'policy_id', 'Tabla de impuesto a la renta')

    def _build_parameters_dict(self):
        self.ensure_one()
        brackets = [{'from': bracket.income_from, 'to': (None if bracket.open_ended else bracket.income_to),
                      'base': bracket.base_tax, 'rate': bracket.rate}
                    for bracket in self.tax_bracket_ids.sorted('sequence')]
        values = {key: self[key] for key in STRUCTURED_PARAMETER_FIELDS}
        values['tax_brackets'] = brackets
        return values

    def _sync_parameters_json(self):
        """Recalcula `parameters` (el JSON que consume engine.calculate()) a partir de los
        campos tipados. Se llama después de escribir cualquier campo tipado o la tabla de
        impuesto, nunca desde el propio write() de `parameters` (evita recursión)."""
        for policy in self:
            policy.with_context(_erpec_payroll_token=_INTERNAL).write(
                {'parameters': json.dumps(policy._build_parameters_dict(), sort_keys=True)})

    def _apply_parameters_json(self, json_text):
        """Dirección inversa: si `parameters` se escribe directamente (compatibilidad con
        demo_parameters.py y pruebas existentes que crean la versión solo con el JSON), puebla
        los campos tipados a partir de él para que el formulario los muestre correctamente."""
        for policy in self:
            try:
                params = json.loads(json_text or '{}')
            except (ValueError, TypeError):
                params = None
            if not isinstance(params, dict):
                _logger.warning('Parámetros de nómina ilegibles: los campos del formulario no cambian. code=PAYROLL_PARAMETERS '
                                'statusCode=422 correlationId=%s userId=%s policy=%s', uuid.uuid4(), self.env.uid, policy.id)
                continue
            values = {key: params[key] for key in STRUCTURED_PARAMETER_FIELDS if key in params}
            if 'tax_brackets' in params:
                policy.tax_bracket_ids.with_context(_erpec_payroll_token=_INTERNAL).unlink()
                values['tax_bracket_ids'] = [(0, 0, {
                    'sequence': index, 'income_from': bracket.get('from', 0),
                    'income_to': bracket.get('to') or 0, 'open_ended': bracket.get('to') is None,
                    'base_tax': bracket.get('base', 0), 'rate': bracket.get('rate', 0),
                }) for index, bracket in enumerate(params.get('tax_brackets', []))]
            if values:
                policy.with_context(_erpec_payroll_token=_INTERNAL).write(values)

    @api.depends('parameters')
    def _compute_parameter_summary(self):
        for policy in self:
            try:
                params=json.loads(policy.parameters or '{}')
                policy.parameter_summary='\n'.join([f"Salario básico: USD {params.get('minimum_salary',0):.2f}",f"IESS personal: {params.get('personal_rate',0)*100:.2f}%",f"IESS patronal: {params.get('employer_rate',0)*100:.2f}%",f"Fondo de reserva: {params.get('reserve_rate',0)*100:.2f}%",f"Contribución IECE/SECAP: {params.get('employer_other_rate',0)*100:.2f}%",f"Divisor salarial: {params.get('monthly_hours',0)}",f"Límite gastos personales sin cargas: USD {params.get('expense_limit',0):.2f}",f"Rebaja: {params.get('rebate_rate',0)*100:.0f}%"]+[f"Renta anual desde {item['from']} hasta {item['to'] if item['to'] is not None else 'en adelante'}: base {item['base']}, exceso {item['rate']*100:.0f}%" for item in params.get('tax_brackets',[])])
            except (ValueError,TypeError,KeyError):
                policy.parameter_summary='Configuración incompleta; revisar antes de activar.'

    source_reference = fields.Text('Fuentes y revisión normativa', required=True)
    synthetic = fields.Boolean('Empleados y operaciones de demostración', default=True)
    state = fields.Selection([('draft','En revisión'), ('active','Versión activa')], default='draft', readonly=True, string='Estado')
    mapping_ids = fields.One2many('erpec.payroll.mapping','policy_id','Mapeo contable')
    # No required=True aquí a propósito: la siembra automática de parámetros nacionales
    # (hooks.post_init_hook) crea la versión antes de que exista necesariamente un diario
    # de nómina, para no depender del orden de carga del plan de cuentas de la empresa (ver
    # hooks.py). action_activate() ya exige un diario válido de la misma empresa antes de
    # activar, así que la falta de diario en un borrador recién sembrado no permite calcular
    # nómina real -- solo evita repetir la captura de los parámetros legales en cada cliente.
    journal_id = fields.Many2one('account.journal','Diario de nómina')
    opening_balance_account_id = fields.Many2one('account.account','Contrapartida de saldos iniciales',help='Cuenta puente/suspenso contra la que se registran los saldos iniciales migrados (A4); no es una cuenta de gasto -- el gasto ya se reconoció en el sistema de origen.')
    _sql_constraints = [('version_unique','unique(company_id,name)','La versión ya existe en esta empresa.')]

    def action_reload_from_json(self):
        """Rellena los campos tipados a partir del `parameters` ya guardado. Necesario para
        versiones creadas antes de que existieran los campos tipados (una actualización de
        módulo agrega columnas nuevas con su valor por defecto en cero; no reescribe registros
        existentes) -- bug real encontrado por el titular en una versión activa del 11-09-2026
        que mostraba ceros en "Parámetros legales" pese a tener un JSON correcto. Funciona
        también sobre una versión ya activa (usa el token interno dentro de
        _apply_parameters_json), porque no cambia ningún valor: solo hace visibles como campos
        los mismos datos que ya estaban en el JSON."""
        self.check_access('write')
        for policy in self:
            policy._apply_parameters_json(policy.parameters)
        return True

    def action_activate(self):
        self.ensure_one(); manager(self.env);self.check_access('write')
        self.env.cr.execute('UPDATE erpec_payroll_policy SET write_date=NOW() WHERE id=%s',[self.id]);self.invalidate_recordset()
        if not self.synthetic:
            raise ValidationError('La migración productiva está pendiente de equivalencia integral y revisión laboral. Utiliza la demo sintética mientras se completan los casos pendientes.')
        try:
            params = json.loads(self.parameters)
        except (ValueError, TypeError):
            raise ValidationError('Los parámetros deben ser un objeto JSON válido.') from None
        try:
            validate_parameters(params)
        except (ValueError, TypeError, KeyError) as error:
            raise ValidationError(str(error)) from None
        self.env.cr.execute('UPDATE res_company SET write_date=NOW() WHERE id=%s', [self.company_id.id])
        if not isinstance(params, dict) or not self.authorization.strip() or self.journal_id.company_id != self.company_id:
            raise ValidationError('Revisa parámetros, autorización y diario de la misma empresa.')
        if self.search_count([('company_id','=',self.company_id.id),('year','=',self.year),('state','=','active'),('id','!=',self.id)]):
            raise ValidationError('Ya existe una autoridad activa para esta empresa y año. Planifica un cambio de versión sin solapar cálculos.')
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'state':'active'})
        return True

    def write(self, values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL and (any(policy.state == 'active' for policy in self) or 'state' in values):
            raise ValidationError('La versión activa es inmutable; prepara una nueva versión para la migración.')
        has_structured = bool(set(values) & (set(STRUCTURED_PARAMETER_FIELDS) | {'tax_bracket_ids'}))
        has_json = 'parameters' in values
        result = super().write(values)
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            if has_structured:
                self._sync_parameters_json()
            elif has_json:
                self._apply_parameters_json(values['parameters'])
        return result

    @api.model_create_multi
    def create(self, values_list):
        if any(values.get('state','draft') != 'draft' for values in values_list):
            raise ValidationError('Activa los parámetros desde su acción de revisión.')
        records = super().create(values_list)
        for record, values in zip(records, values_list):
            has_structured = bool(set(values) & (set(STRUCTURED_PARAMETER_FIELDS) | {'tax_bracket_ids'}))
            has_json = 'parameters' in values
            if has_structured:
                record._sync_parameters_json()
            elif has_json:
                record._apply_parameters_json(values['parameters'])
        return records


class TaxBracket(models.Model):
    _name = 'erpec.payroll.tax.bracket'
    _description = 'Tramo de la tabla de impuesto a la renta de una versión de nómina'
    _order = 'policy_id, sequence'
    policy_id = fields.Many2one('erpec.payroll.policy', required=True, ondelete='cascade', string='Política')
    sequence = fields.Integer('Orden', required=True, default=0)
    income_from = fields.Float('Desde (base anual)', required=True)
    income_to = fields.Float('Hasta (base anual)')
    open_ended = fields.Boolean('Último tramo (sin límite superior)')
    base_tax = fields.Float('Impuesto de la fracción básica', required=True)
    rate = fields.Float('Porcentaje sobre el exceso', required=True)

    def _check_edit(self):
        if any(bracket.policy_id.state != 'draft' for bracket in self):
            raise ValidationError('La tabla de renta de una versión activa no puede modificarse.')

    @api.model_create_multi
    def create(self, values_list):
        records = super().create(values_list)
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            records._check_edit()
            records.policy_id._sync_parameters_json()
        return records

    def write(self, values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            self._check_edit()
        result = super().write(values)
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            self.policy_id._sync_parameters_json()
        return result

    def unlink(self):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            self._check_edit()
        policies = self.policy_id
        result = super().unlink()
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            policies._sync_parameters_json()
        return result


class Mapping(models.Model):
    _name = 'erpec.payroll.mapping'
    _description = 'Mapeo contable versionado de nómina'
    policy_id = fields.Many2one('erpec.payroll.policy',required=True,ondelete='cascade', string='Política')
    company_id = fields.Many2one(related='policy_id.company_id',store=True, string='Empresa')
    concept = fields.Selection(CONCEPTS,required=True,string='Concepto')
    debit_id = fields.Many2one('account.account','Cuenta de débito')
    credit_id = fields.Many2one('account.account','Cuenta de crédito')
    _sql_constraints = [('concept_unique','unique(policy_id,concept)','El concepto ya tiene un mapeo en esta versión.')]

    def _check_edit(self):
        for policy in self.policy_id.sorted('id'):
            policy.check_access('write')
            self.env.cr.execute('UPDATE erpec_payroll_policy SET write_date=NOW() WHERE id=%s',[policy.id]);policy.invalidate_recordset()
        if any(record.policy_id.state != 'draft' for record in self):
            raise ValidationError('El mapeo de una versión activa no puede modificarse.')

    @api.model_create_multi
    def create(self, values_list):
        records = super().create(values_list); records._check_edit(); return records

    def write(self, values):
        self._check_edit(); result=super().write(values); self._check_edit(); return result

    def unlink(self):
        self._check_edit(); return super().unlink()


BENEFIT_CATEGORIES=[('bono','Bono'),('comision','Comisión'),('alimentacion','Alimentación'),
    ('transporte','Transporte'),('vivienda','Vivienda'),('seguro','Seguro privado'),('otro','Otro')]
