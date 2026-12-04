"""Saldos iniciales, beneficios adicionales y anticipos."""
import hashlib
import json
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from .models import BENEFIT_CATEGORIES, CONCEPTS, _INTERNAL, manager


class OpeningBalance(models.Model):
    _name='erpec.payroll.opening.balance'
    _description='Carga de saldos iniciales de nómina (migración desde otro sistema)'
    _inherit=['mail.thread']
    company_id=fields.Many2one('res.company','Empresa',required=True,default=lambda self:self.env.company)
    policy_id=fields.Many2one('erpec.payroll.policy','Versión y autoridad',required=True)
    employee_id=fields.Many2one('hr.employee','Empleado',required=True)
    partner_id=fields.Many2one('res.partner','Tercero para préstamos/anticipos',required=True)
    as_of_date=fields.Date('Fecha de corte',required=True)
    thirteenth_accrued=fields.Float('Décimo tercero acumulado no pagado')
    fourteenth_accrued=fields.Float('Décimo cuarto acumulado no pagado')
    vacation_accrued=fields.Float('Vacaciones acumuladas (valor)')
    reserve_accrued=fields.Float('Fondo de reserva acumulado no pagado')
    loan_balance=fields.Float('Saldo de préstamos pendiente')
    advance_balance=fields.Float('Saldo de anticipos pendiente')
    source_reference=fields.Text('Origen de los datos',required=True,help='De dónde provienen estos valores: sistema anterior, libros manuales, planilla del contador, etc.')
    source_hash=fields.Char('Huella del origen',readonly=True,copy=False)
    state=fields.Selection([('draft','Borrador'),('dry_run','Previsualizado'),('committed','Cargado'),('reverted','Revertido')],default='draft',readonly=True,string='Estado')
    preview_summary=fields.Text('Vista previa (dry-run)',readonly=True)
    move_id=fields.Many2one('account.move','Asiento',readonly=True,copy=False)
    reversal_id=fields.Many2one('account.move','Asiento inverso',readonly=True,copy=False)
    _sql_constraints=[('employee_once_per_policy','unique(policy_id,employee_id)','Este empleado ya tiene una carga de saldos iniciales en esta versión.')]

    def _lock(self):
        self.ensure_one();manager(self.env);self.check_access('write')
        self.env.cr.execute('UPDATE erpec_payroll_opening_balance SET write_date=NOW() WHERE id=%s',[self.id]);self.invalidate_recordset()

    @api.constrains('company_id','policy_id','employee_id','partner_id')
    def _check_company_links(self):
        for record in self:
            if record.policy_id.company_id!=record.company_id or record.employee_id.company_id!=record.company_id or (record.partner_id.company_id and record.partner_id.company_id!=record.company_id):
                raise ValidationError('Empleado, tercero y versión deben pertenecer a la misma empresa.')

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            for record in self.sorted('id'):
                record._lock()
            if any(record.state=='committed' for record in self):
                raise ValidationError('Una carga ya contabilizada es inmutable; revierte antes de corregir sus valores.')
        return super().write(values)

    def unlink(self):
        if any(record.state=='committed' for record in self):
            raise ValidationError('No se elimina una carga ya contabilizada; revierte primero.')
        return super().unlink()

    def _amounts(self):
        self.ensure_one()
        return [('thirteenth',self.thirteenth_accrued,'benefit'),('fourteenth',self.fourteenth_accrued,'benefit'),
                ('vacation',self.vacation_accrued,'benefit'),('reserve_iess',self.reserve_accrued,'benefit'),
                ('loans',self.loan_balance,'receivable'),('advances',self.advance_balance,'receivable')]

    def _compute_source_hash(self):
        self.ensure_one()
        payload=json.dumps({'employee_id':self.employee_id.id,'as_of_date':fields.Date.to_string(self.as_of_date),
            'thirteenth_accrued':self.thirteenth_accrued,'fourteenth_accrued':self.fourteenth_accrued,
            'vacation_accrued':self.vacation_accrued,'reserve_accrued':self.reserve_accrued,
            'loan_balance':self.loan_balance,'advance_balance':self.advance_balance,
            'source_reference':self.source_reference},sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()

    def _build_lines(self):
        self.ensure_one()
        policy=self.policy_id
        if policy.state!='active':
            raise ValidationError('La versión de parámetros debe estar activa.')
        if not policy.opening_balance_account_id:
            raise ValidationError('La versión no tiene configurada la cuenta de contrapartida de saldos iniciales.')
        labels=dict(CONCEPTS)
        lines=[]
        for concept,amount,kind in self._amounts():
            if not amount:
                continue
            mapping=policy.mapping_ids.filtered(lambda item,concept=concept:item.concept==concept)
            if not mapping or not mapping.credit_id:
                raise ValidationError('Falta el mapeo contable de '+labels.get(concept,concept)+' en la versión seleccionada.')
            account=mapping.credit_id
            if account.deprecated or self.company_id not in account.company_ids:
                raise ValidationError('El mapeo usa una cuenta ajena o deshabilitada.')
            name='Saldo inicial '+labels.get(concept,concept)+' · '+self.employee_id.name
            if kind=='benefit':
                lines.append({'name':name,'account_id':policy.opening_balance_account_id.id,'debit':amount,'credit':0,'partner_id':self.partner_id.id})
                lines.append({'name':name,'account_id':account.id,'debit':0,'credit':amount,'partner_id':self.partner_id.id})
            else:
                lines.append({'name':name,'account_id':account.id,'debit':amount,'credit':0,'partner_id':self.partner_id.id})
                lines.append({'name':name,'account_id':policy.opening_balance_account_id.id,'debit':0,'credit':amount,'partner_id':self.partner_id.id})
        if not lines:
            raise ValidationError('No hay ningún saldo distinto de cero para cargar.')
        return lines

    def action_dry_run(self):
        self.ensure_one();self._lock()
        if self.state=='committed':
            raise ValidationError('Ya está contabilizada; revierte antes de previsualizar de nuevo.')
        lines=self._build_lines()
        summary='\n'.join('%s: %s %.2f'%(line['name'],'debe' if line['debit'] else 'haber',line['debit'] or line['credit']) for line in lines)
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'preview_summary':summary,'source_hash':self._compute_source_hash(),'state':'dry_run'})
        return True

    def action_commit(self):
        self.ensure_one();self._lock()
        if self.state!='dry_run':
            raise ValidationError('Genera primero la vista previa (dry-run) antes de contabilizar.')
        current_hash=self._compute_source_hash()
        if current_hash!=self.source_hash:
            raise ValidationError('Los datos cambiaron desde la vista previa; genera una nueva antes de contabilizar.')
        if self.search_count([('id','!=',self.id),('company_id','=',self.company_id.id),('source_hash','=',current_hash),('state','=','committed')]):
            raise ValidationError('Este origen ya se cargó antes; evita duplicar el saldo inicial.')
        move_lines=[(0,0,line) for line in self._build_lines()]
        move=self.env['account.move'].with_context(_erpec_payroll_token=_INTERNAL).create({'erpec_payroll_opening_balance_id':self.id,'move_type':'entry','company_id':self.company_id.id,'journal_id':self.policy_id.journal_id.id,'date':self.as_of_date,'ref':'Saldo inicial nómina · '+self.employee_id.name,'line_ids':move_lines})
        move.action_post()
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'move_id':move.id,'state':'committed'})
        return True

    def action_revert(self):
        self.ensure_one();self._lock()
        if self.state!='committed':
            raise ValidationError('Solo se revierte una carga ya contabilizada.')
        if self.move_id.line_ids.filtered(lambda line:line.reconciled or line.matched_debit_ids or line.matched_credit_ids):
            raise ValidationError('Revisa y revierte los pagos conciliados antes de corregir el saldo inicial.')
        reverse=self.move_id.with_context(_erpec_payroll_token=_INTERNAL)._reverse_moves([{'date':fields.Date.today(),'ref':'Reversión saldo inicial · '+self.employee_id.name}],cancel=True)
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'reversal_id':reverse.id,'state':'reverted'})
        return True


class BenefitType(models.Model):
    _name='erpec.payroll.benefit.type'
    _description='Beneficio propio de nómina configurado por la empresa (no un parámetro legal)'
    _check_company_auto=True
    name=fields.Char('Nombre',required=True)
    company_id=fields.Many2one('res.company','Empresa',required=True,default=lambda self:self.env.company)
    category=fields.Selection(BENEFIT_CATEGORIES,'Categoría',required=True,default='otro')
    # taxable decide si el beneficio grava impuesto a la renta (se suma a `base`/`gross` según
    # corresponda) o no grava nada (igual que non_taxable_income). iess_contributable decide,
    # solo cuando taxable=True, si además grava IESS (entra a `base`, igual que bonus/commission)
    # o si grava renta pero no IESS (caso 3, DI25-03: mismo tratamiento que vacation_payout;
    # catálogo RDEP, campo sobSuelComRemu, "materia NO gravada de seguridad social"). Ya no hace
    # falta tratar "IESS sí/no" como indistinguible del impuesto a la renta: el motor separa
    # ambos desde que existe vacation_payout.
    taxable=fields.Boolean('Grava impuesto a la renta',default=True,
        help='Activado: el beneficio se suma a la base gravable de impuesto a la renta. '
             'Desactivado: se suma solo al ingreso bruto, sin gravar nada (igual que un ingreso no gravado). '
             'Este campo ya no decide el aporte a IESS por sí solo: ver "Aportable a IESS".')
    iess_contributable=fields.Selection([('SI','Sí'),('NO','No')],'Aportable a IESS',default='SI',required=True,
        help='Solo tiene efecto si el beneficio grava impuesto a la renta. Por defecto SÍ (aporta, '
             'igual que una bonificación). Elegir NO es una decisión de la empresa, no una verificación '
             'del sistema: se registra como referencia el art. 14 de la Ley de Seguridad Social (Ley 55, '
             'Registro Oficial Suplemento 465, 30-11-2001), que exonera de materia gravada IESS conceptos '
             'como alimentación, atención médica, seguros de vida/accidentes, ropa/herramientas de trabajo '
             'y beneficios de orden social sin privilegio (tope conjunto del 20 % de la retribución '
             'monetaria gravada) — no cualquier beneficio califica.')
    active=fields.Boolean('Activo',default=True)
    note=fields.Text('Descripción y justificación')
    _sql_constraints=[('name_unique','unique(company_id,name)','Ya existe un beneficio con ese nombre en esta empresa.')]

    def write(self, values):
        if 'taxable' in values or 'iess_contributable' in values:
            used = self.env['erpec.payroll.benefit.line'].search_count([
                ('benefit_type_id', 'in', self.ids), ('line_id.period_id.state', '!=', 'draft')])
            if used and any(
                    ('taxable' in values and item.taxable != values['taxable'])
                    or ('iess_contributable' in values and item.iess_contributable != values['iess_contributable'])
                    for item in self):
                raise ValidationError('El tratamiento de un beneficio calculado es inmutable; crea otra versión para períodos futuros.')
        return super().write(values)


class BenefitLine(models.Model):
    _name='erpec.payroll.benefit.line'
    _description='Beneficio asignado a un empleado en un período de nómina'
    _check_company_auto=True
    line_id=fields.Many2one('erpec.payroll.line','Línea de nómina',required=True,ondelete='cascade')
    company_id=fields.Many2one(related='line_id.company_id',store=True, string='Empresa')
    benefit_type_id=fields.Many2one('erpec.payroll.benefit.type','Beneficio',required=True,check_company=True)
    amount=fields.Float('Monto',required=True)
    note=fields.Text('Nota')

    @api.constrains('amount')
    def _check_amount(self):
        for line in self:
            if line.amount<=0:
                raise ValidationError('El monto del beneficio debe ser positivo.')

    def _check_edit(self):
        for benefit in self:
            benefit.line_id.period_id._lock()
        if any(benefit.line_id.period_id.state!='draft' for benefit in self):
            raise ValidationError('Reabre el cálculo antes de cambiar los beneficios del período.')

    @api.model_create_multi
    def create(self,values_list):
        records=super().create(values_list);records._check_edit();return records

    def write(self,values):
        self._check_edit();result=super().write(values);self._check_edit();return result

    def unlink(self):
        self._check_edit();return super().unlink()


class Advance(models.Model):
    _name='erpec.payroll.advance'
    _description='Anticipo o préstamo de un empleado, con cuota fija hasta saldarse'
    _inherit=['mail.thread']
    _check_company_auto=True
    employee_id=fields.Many2one('hr.employee','Empleado',required=True,check_company=True)
    company_id=fields.Many2one('res.company','Empresa',required=True,default=lambda self:self.env.company)
    advance_type=fields.Selection([('anticipo','Anticipo'),('prestamo','Préstamo')],'Tipo',required=True,default='anticipo')
    amount_total=fields.Float('Monto total',required=True)
    installment_amount=fields.Float('Cuota mensual',required=True)
    # start_year/start_month: primer período de nómina en el que empieza a descontarse; no
    # necesariamente el período en que se entregó el dinero (p. ej. un anticipo entregado a
    # mitad de mes puede empezar a descontarse el mes siguiente).
    start_year=fields.Integer('Año de inicio de descuento',required=True)
    start_month=fields.Integer('Mes de inicio de descuento',required=True)
    state=fields.Selection([('draft','Borrador'),('approved','Aprobado'),('cancelled','Cancelado')],
        default='draft',required=True,readonly=True,string='Estado')
    reason=fields.Text('Motivo',required=True)
    approved_by=fields.Many2one('res.users','Aprobado por',readonly=True,copy=False)
    approved_at=fields.Datetime('Aprobado el',readonly=True,copy=False)
    deduction_ids=fields.One2many('erpec.payroll.advance.deduction','advance_id','Cuotas aplicadas',readonly=True)
    balance=fields.Float('Saldo pendiente',compute='_compute_balance',store=True)
    settled=fields.Boolean('Saldado',compute='_compute_balance',store=True)

    @api.depends('amount_total','deduction_ids.amount','deduction_ids.line_id.period_id.state')
    def _compute_balance(self):
        for advance in self:
            advance.balance=advance.amount_total-sum(advance.deduction_ids.filtered(lambda item:item.line_id.period_id.state!='reversed').mapped('amount'))
            advance.settled=advance.balance<=0

    @api.constrains('amount_total','installment_amount')
    def _check_amounts(self):
        for advance in self:
            if advance.amount_total<=0:
                raise ValidationError('El monto total debe ser positivo.')
            if not 0<advance.installment_amount<=advance.amount_total:
                raise ValidationError('La cuota mensual debe ser positiva y no mayor al monto total.')

    @api.constrains('start_month')
    def _check_start_month(self):
        for advance in self:
            if not 1<=advance.start_month<=12:
                raise ValidationError('El mes de inicio de descuento debe estar entre 1 y 12.')

    def _lock(self):
        self.ensure_one();manager(self.env);self.check_access('write')
        self.env.cr.execute('UPDATE erpec_payroll_advance SET write_date=NOW() WHERE id=%s',[self.id]);self.invalidate_recordset()

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            for advance in self.sorted('id'):
                advance._lock()
            if any(advance.state=='approved' for advance in self) and set(values)-{'reason'}:
                raise ValidationError('Un anticipo/préstamo aprobado es inmutable; cancélalo y crea uno nuevo si hubo un error.')
        return super().write(values)

    def unlink(self):
        if any(advance.state=='approved' for advance in self):
            raise ValidationError('No se elimina un anticipo/préstamo aprobado; cancélalo en su lugar.')
        return super().unlink()

    def action_approve(self):
        self.ensure_one();manager(self.env);self.check_access('write')
        if self.state!='draft':
            raise ValidationError('Solo se aprueba un anticipo/préstamo en borrador.')
        if not self.reason.strip():
            raise ValidationError('Registra el motivo antes de aprobar.')
        self.with_context(_erpec_payroll_token=_INTERNAL).write(
            {'state':'approved','approved_by':self.env.user.id,'approved_at':fields.Datetime.now()})
        return True

    def action_cancel(self):
        self.ensure_one();manager(self.env);self.check_access('write')
        if self.state=='cancelled':
            return True
        if self.deduction_ids:
            raise ValidationError('Ya tiene cuotas descontadas; no se cancela un anticipo/préstamo en curso.')
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'state':'cancelled'})
        return True


class AdvanceDeduction(models.Model):
    _name='erpec.payroll.advance.deduction'
    _description='Cuota de un anticipo/préstamo aplicada a un período de nómina (solo generado por el cálculo)'
    advance_id=fields.Many2one('erpec.payroll.advance','Anticipo/préstamo',required=True,ondelete='cascade')
    line_id=fields.Many2one('erpec.payroll.line','Línea de nómina',required=True,ondelete='cascade')
    amount=fields.Float('Monto',required=True)
    period_state=fields.Selection(related='line_id.period_id.state',string='Estado del período',readonly=True)
    _sql_constraints=[('line_once','unique(advance_id,line_id)','Este período ya tiene una cuota registrada para este anticipo/préstamo.')]

    @api.model_create_multi
    def create(self,values_list):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            raise ValidationError('Las cuotas se generan solo al calcular el período; no se crean a mano.')
        return super().create(values_list)

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            raise ValidationError('Las cuotas se generan solo al calcular el período; no se editan a mano.')
        return super().write(values)

    def unlink(self):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            raise ValidationError('Las cuotas se generan solo al calcular el período; no se eliminan a mano.')
        return super().unlink()
