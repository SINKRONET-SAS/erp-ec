"""Períodos de nómina: cálculo, aprobación y contabilización."""
import hashlib
import json
import uuid
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from .engine import calculate
from .models import CONCEPTS, _INTERNAL, manager


class Period(models.Model):
    _name = 'erpec.payroll.period'
    _description = 'Período de nómina nativa'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    name = fields.Char('Referencia del cierre', required=True, default=lambda self: uuid.uuid4().hex)
    company_id = fields.Many2one('res.company',required=True,default=lambda self:self.env.company, string='Empresa')
    policy_id = fields.Many2one('erpec.payroll.policy','Versión y autoridad',required=True)
    month = fields.Integer('Mes',required=True)
    year = fields.Integer(related='policy_id.year',store=True)
    version = fields.Integer('Versión del cierre',required=True,default=1)
    state = fields.Selection([('draft','Novedades'),('calculated','Calculado'),('closed','Cierre aprobado'),('posted','Contabilizado'),('reversed','Revertido')],default='draft',readonly=True,string='Estado')
    line_ids = fields.One2many('erpec.payroll.line','period_id','Empleados y novedades')
    move_id = fields.Many2one('account.move','Asiento',readonly=True,copy=False)
    reversal_id = fields.Many2one('account.move','Asiento inverso',readonly=True,copy=False)
    correction_of_id = fields.Many2one('erpec.payroll.period','Corrección de',readonly=True,copy=False)
    last_error = fields.Text('Último error',readonly=True)
    next_action = fields.Text('Alcance',default='Empleados ficticios con parámetros reales Ecuador 2026 (privado general continental, sin cargas familiares ni exenciones especiales). Proyección mensual; no genera formularios ni pagos oficiales. La API de SKNOMINA existe y permanece disponible. La activación real del motor nativo requiere equivalencia integral, validación normativa y corte de autoridad por empresa.',readonly=True)
    _sql_constraints = [('period_version_unique','unique(company_id,year,month,version)','Este período y versión ya existen.')]

    def _lock(self):
        self.ensure_one(); manager(self.env); self.check_access('write')
        self.env.cr.execute('UPDATE erpec_payroll_period SET write_date=NOW() WHERE id=%s RETURNING id',[self.id]);self.invalidate_recordset()

    def _update(self, values):
        return self.with_context(_erpec_payroll_token=_INTERNAL).write(values)

    @api.model_create_multi
    def create(self, values_list):
        if any(set(values)&{'state','move_id','reversal_id','correction_of_id'} for values in values_list) and self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            raise ValidationError('Los resultados se generan mediante acciones de nómina.')
        return super().create(values_list)

    def write(self, values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            for period in self.sorted('id'):
                period._lock()
            if set(values)&{'state','move_id','reversal_id','correction_of_id','last_error'} or any(period.state!='draft' for period in self):
                raise ValidationError('Reabre las novedades o crea una corrección; no se sobrescriben cierres.')
        return super().write(values)

    @api.constrains('company_id','policy_id','month','version')
    def _check_period(self):
        for period in self:
            if period.company_id!=period.policy_id.company_id or not 1<=period.month<=12 or period.version<1:
                raise ValidationError('Revisa empresa, mes y versión del período.')

    def action_calculate(self):
        self._lock()
        if self.state not in ('draft','calculated'):
            raise ValidationError('El cierre no se recalcula; utiliza una corrección.')
        policy=self.policy_id
        if policy.state!='active' or policy.authority!='native' or policy.company_id!=self.company_id:
            raise ValidationError('La versión debe estar activa y asignar el cálculo nativo a esta empresa.')
        if not policy.synthetic or self.company_id.vat or 'DEMO' not in self.company_id.name or not self.line_ids or not 1<=self.month<=12:
            raise ValidationError('Este incremento admite únicamente una empresa DEMO sin RUC, un mes válido y empleados sintéticos.')
        self.line_ids._check_company_links()
        params=json.loads(policy.parameters)
        for line in self.line_ids:
            if line.employee_id.company_id!=self.company_id:
                raise ValidationError('El empleado pertenece a otra empresa.')
            try:
                data=line._inputs()
                result=calculate(data,params,self.year,self.month)
            except (ValueError,TypeError,KeyError) as error:
                raise ValidationError('Revisa las novedades del empleado: '+str(error)) from None
            line.with_context(_erpec_payroll_token=_INTERNAL).write({'result':json.dumps(result,sort_keys=True),'input_hash':hashlib.sha256((json.dumps(data,sort_keys=True)+policy.parameters).encode()).hexdigest()})
            line._sync_advance_deductions()
        self._update({'state':'calculated','last_error':False})
        return True

    def action_reopen(self):
        self._lock()
        if self.state!='calculated':
            raise ValidationError('Solo se reabre un cálculo que aún no está aprobado.')
        self._update({'state':'draft'})
        return True

    def action_close(self):
        self._lock()
        if self.state!='calculated' or any(not line.approved for line in self.line_ids):
            raise ValidationError('Calcula y aprueba las novedades de todos los empleados antes del cierre.')
        self._update({'state':'closed'})
        for line in self.line_ids:
            line._send_payslip()
        return True

    def action_post(self):
        self._lock()
        if self.move_id:
            return {'type':'ir.actions.act_window','res_model':'account.move','res_id':self.move_id.id,'view_mode':'form'}
        if self.state!='closed':
            raise ValidationError('Aprueba el cierre del período antes de contabilizar.')
        lines=[]
        for payroll in self.line_ids:
            result=json.loads(payroll.result)
            for concept,label in CONCEPTS:
                amount=result[concept]
                if not amount:
                    continue
                mapping=self.policy_id.mapping_ids.filtered(lambda item:item.concept==concept)
                if not mapping or (concept=='gross' and not mapping.debit_id) or (concept in ('net','personal_iess','tax','advances','loans','other_deductions') and not mapping.credit_id) or (concept not in ('gross','net','personal_iess','tax','advances','loans','other_deductions') and (not mapping.debit_id or not mapping.credit_id)):
                    raise ValidationError('Falta el mapeo contable de '+label)
                for account,side in [(mapping.debit_id,'debit'),(mapping.credit_id,'credit')]:
                    if account:
                        if account.deprecated or self.company_id not in account.company_ids:
                            raise ValidationError('El mapeo usa una cuenta ajena o deshabilitada.')
                        values={'name':label+' · '+payroll.employee_id.name,'account_id':account.id,side:amount,'partner_id':payroll.partner_id.id}
                        if side=='debit' and payroll.analytic_id:
                            values['analytic_distribution']={str(payroll.analytic_id.id):100}
                        lines.append((0,0,values))
        if abs(sum(item[2].get('debit',0)-item[2].get('credit',0) for item in lines))>self.company_id.currency_id.rounding/2:
            raise ValidationError('El mapeo produce un asiento desequilibrado; corrígelo antes de publicar.')
        move=self.env['account.move'].with_context(_erpec_payroll_token=_INTERNAL).create({'erpec_payroll_id':self.id,'move_type':'entry','company_id':self.company_id.id,'journal_id':self.policy_id.journal_id.id,'date':fields.Date.today(),'ref':'Nómina '+self.name,'line_ids':lines})
        move.action_post()
        self._update({'move_id':move.id,'state':'posted'})
        return {'type':'ir.actions.act_window','res_model':'account.move','res_id':move.id,'view_mode':'form'}

    def action_reverse(self):
        self._lock()
        if self.reversal_id:
            return True
        if self.state!='posted':
            raise ValidationError('Solo se revierte un cierre contabilizado.')
        if self.move_id.line_ids.filtered(lambda line:line.reconciled or line.matched_debit_ids or line.matched_credit_ids):
            raise ValidationError('Revisa y revierte los pagos conciliados antes de corregir la nómina.')
        reverse=self.move_id.with_context(_erpec_payroll_token=_INTERNAL)._reverse_moves([{'date':fields.Date.today(),'ref':'Reversión nómina '+self.name}],cancel=True)
        self._update({'reversal_id':reverse.id,'state':'reversed'})
        return True

    def action_correct(self):
        self._lock()
        if self.state!='reversed':
            raise ValidationError('Revierte el asiento antes de generar la corrección.')
        existing=self.search([('correction_of_id','=',self.id)],limit=1)
        if not existing:
            existing=self.with_context(_erpec_payroll_token=_INTERNAL).create({'name':self.name+' / corrección','company_id':self.company_id.id,'policy_id':self.policy_id.id,'month':self.month,'version':self.version+1,'correction_of_id':self.id,'line_ids':[(0,0,{'employee_id':line.employee_id.id,'partner_id':line.partner_id.id,'analytic_id':line.analytic_id.id,**line._copy_inputs(),'benefit_line_ids':[(0,0,{'benefit_type_id':benefit.benefit_type_id.id,'amount':benefit.amount,'note':benefit.note}) for benefit in line.benefit_line_ids]}) for line in self.line_ids]})
        return {'type':'ir.actions.act_window','res_model':self._name,'res_id':existing.id,'view_mode':'form'}
