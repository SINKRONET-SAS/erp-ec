"""Líneas de rol y su enlace con los asientos nativos."""
import json
import uuid
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from .models import _INTERNAL, _logger


class Line(models.Model):
    _name='erpec.payroll.line'
    _description='Empleado y novedades de un período'
    period_id=fields.Many2one('erpec.payroll.period',required=True,ondelete='cascade', string='Período')
    company_id=fields.Many2one(related='period_id.company_id',store=True, string='Empresa')
    employee_id=fields.Many2one('hr.employee','Empleado sintético',required=True)
    partner_id=fields.Many2one('res.partner','Tercero para pago',required=True)
    analytic_id=fields.Many2one('account.analytic.account','Centro de costo')
    start_date=fields.Date('Ingreso',required=True)
    end_date=fields.Date('Fecha de salida (rol proporcional)',help='Si el empleado sale este mes y se paga primero el rol, el sueldo se prorratea hasta esta fecha (base 30 días). Debe coincidir con la fecha de la salida registrada en Salidas y finiquitos.')
    wage=fields.Float('Salario mensual',required=True)
    bonus=fields.Float('Bonificación')
    commission=fields.Float('Comisión')
    # DI26-F.2 (hallazgo DI26-11): dos vías legítimas y complementarias hacia el mismo total; la ayuda lo explica para evitar el doble registro.
    non_taxable_income=fields.Float('Ingreso no gravado (puntual)',help='Ingreso no gravado de este período que no proviene de un beneficio propio configurado. '
        'Los beneficios propios marcados como "no grava" (pestaña Beneficios propios de la empresa) se suman solos a este valor al calcular: no los registres aquí también.')
    vacation_payout=fields.Float('Liquidación de vacaciones no gozadas',
        help='Caso 3 (DI25-03): pago en dinero de vacaciones acumuladas y no tomadas. Grava impuesto '
             'a la renta pero no IESS (catálogo RDEP vigente, campo sobSuelComRemu); distinto del '
             'devengo mensual de vacaciones tomadas, que ya está incluido en el salario.')
    # Caso 8 (DI25-03): ausencias, verificadas contra el Oficio PGE No. 10097 (16-01-2025) y el
    # art. 152 del Código del Trabajo (reforma 2023). Días de calendario, no laborables; el motor
    # los descuenta de los días normales del período (engine.calculate).
    sick_days=fields.Float('Días de enfermedad (con certificado IESS)',
        help='Los primeros 3 días los paga el empleador al 100 %, sin aporte a IESS (grava impuesto '
             'a la renta). Desde el día 4 el empleador no paga nada: el subsidio lo desembolsa el '
             'IESS directamente; repórtelo como novedad "Subsidiado" en la plataforma del IESS, no '
             'se calcula aquí.')
    maternity_days=fields.Float('Días de licencia de maternidad',
        help='El empleador paga el 25 % de todos los días de licencia; ese 25 % sí aporta a IESS '
             '(continuidad de aportación). El 75 % restante lo paga el IESS directamente.')
    paternity_days=fields.Float('Días de licencia de paternidad',
        help='El empleador paga el 100 % y aporta IESS normalmente (art. 152 Código del Trabajo): '
             'no cambia ningún cálculo frente a un día trabajado. Se registra solo para control de '
             'asistencia y para el expediente laboral.')
    unpaid_leave_days=fields.Float('Días de permiso no pagado',
        help='0 % de pago; no genera base imponible de impuesto a la renta ni aporte a IESS. '
             'Repórtelo como novedad al IESS para suspender la proporcionalidad de días de '
             'aportación del mes.')
    unexcused_absence_days=fields.Float('Días de falta injustificada',
        help='0 % de pago; reduce la base de aportación al IESS y la base gravable de impuesto a '
             'la renta, igual que un permiso no pagado. Se mantiene como campo separado por su '
             'distinto efecto disciplinario/laboral, no por un cálculo distinto.')
    # LE26 (referencia SKNOMINA): evidencia de la licencia por enfermedad. Sin ella el cálculo se rechaza
    # (la ausencia de evidencia es "pendiente de revisión", nunca un descuento del 100 %). Los textos son
    # referencias a un expediente de acceso restringido: no se copian diagnósticos en este registro.
    sick_eligibility=fields.Selection([('eligible','Con derecho al subsidio del IESS'),('ineligible','Sin derecho al subsidio del IESS')],'Calificación del derecho (enfermedad)',
        help='Decisión de RR. HH. con su respaldo. La antigüedad en la empresa no acredita las aportaciones exigidas por el IESS.')
    sick_eligibility_ref=fields.Char('Respaldo de la calificación')
    sick_certificate_ref=fields.Char('Referencia del certificado médico',help='Referencia al expediente de acceso restringido; no escribas el diagnóstico.')
    sick_certificate_origin=fields.Selection([('iess','Certificado del IESS'),('private','Médico particular')],'Origen del certificado')
    sick_validation_ref=fields.Char('Constancia de validación del IESS',help='Obligatoria para días subsidiados con certificado de médico particular.')
    sick_prior_days=fields.Float('Días previos certificados del mismo episodio',help='Días de reposo anteriores al primer día de este período (incluye recaídas y certificados previos). Con ellos los 3 primeros días no se reinician cada mes.')
    sick_continuity_ref=fields.Char('Referencia de continuidad o nuevo episodio')
    sick_annual_days_outside=fields.Float('Días del año pagados al 50 % fuera de este sistema',help='Solo para quien no tiene derecho al subsidio: saldo del límite anual de 60 días registrado en otro sistema.')
    sick_annual_ref=fields.Char('Respaldo del saldo anual')
    sick_iess_rate=fields.Selection([('75','75 %'),('66','66 %')],'Porcentaje del subsidio IESS (informativo)')
    sick_iess_base=fields.Float('Base mensual promedio del IESS (informativo)')
    sick_iess_ref=fields.Char('Calificación o liquidación del IESS')
    sick_complement_pct=fields.Float('Complemento patronal sobre días subsidiados (%)',help='Opcional y documentado; sin él el empleador no completa el salario desde el día 4.')
    sick_complement_ref=fields.Char('Respaldo del complemento patronal')
    result_sick_iess=fields.Float(compute='_compute_totals',string='Subsidio IESS estimado (no incluido en el neto)')
    advances=fields.Float('Anticipos')
    loans=fields.Float('Préstamos')
    other_deductions=fields.Float('Otros descuentos')
    personal_expenses=fields.Float('Proyección de gastos personales')
    hours_50=fields.Float('Horas suplementarias')
    hours_100=fields.Float('Horas extraordinarias')
    night_hours=fields.Float('Horas nocturnas incluidas en el salario')
    monthly_thirteenth=fields.Boolean('Mensualizar décimo tercero')
    monthly_fourteenth=fields.Boolean('Mensualizar décimo cuarto')
    reserve_paid=fields.Boolean('Pagar reserva directamente')
    gross=fields.Float('Ingresos',compute='_compute_totals')
    net=fields.Float('Neto a recibir',compute='_compute_totals')
    deductions=fields.Float('Descuentos',compute='_compute_totals')
    cost=fields.Float('Costo de empresa',compute='_compute_totals')
    # Prefijo result_ para no chocar con los campos de novedades del mismo nombre (p. ej.
    # `advances`/`loans`/`other_deductions` ya existen como entrada; su valor en el resultado es
    # idéntico, así que el reporte de rol de pago (A2) los lee directamente de esos campos).
    result_salary=fields.Float(compute='_compute_totals', string='Sueldo')
    result_overtime=fields.Float(compute='_compute_totals', string='Horas extra')
    result_personal_iess=fields.Float(compute='_compute_totals', string='Aporte personal IESS')
    result_tax=fields.Float(compute='_compute_totals', string='Impuesto a la renta retenido')
    result_thirteenth=fields.Float(compute='_compute_totals', string='Décimo tercero')
    result_fourteenth=fields.Float(compute='_compute_totals', string='Décimo cuarto')
    result_vacation=fields.Float(compute='_compute_totals', string='Vacaciones')
    result_reserve_iess=fields.Float(compute='_compute_totals', string='Fondos de reserva')
    result_employer_iess=fields.Float(compute='_compute_totals', string='Aporte patronal IESS')
    result_employer_other=fields.Float(compute='_compute_totals', string='Otros aportes patronales')
    # result_advances/result_loans: el total REAL descontado (lo escrito a mano en advances/loans
    # más lo resuelto automáticamente desde el libro de anticipos y préstamos, ver
    # _resolve_advance_entries) puede ser mayor que el campo advances/loans de la línea, que solo
    # guarda la parte manual. El rol de pago (A2, reports.xml) debe mostrar este total, no el
    # campo manual -- de lo contrario subestimaría el descuento real que ya afecta gross/net/cost.
    result_advances=fields.Float(compute='_compute_totals', string='Anticipos descontados')
    result_loans=fields.Float(compute='_compute_totals', string='Préstamos descontados')

    benefit_line_ids=fields.One2many('erpec.payroll.benefit.line','line_id','Beneficios del período')
    advance_deduction_ids=fields.One2many('erpec.payroll.advance.deduction','line_id','Cuotas de anticipos/préstamos aplicadas',readonly=True)

    _RESULT_FIELD_MAP = {
        'gross': 'gross', 'net': 'net', 'deductions': 'deductions', 'cost': 'cost',
        'salary': 'result_salary', 'overtime': 'result_overtime', 'personal_iess': 'result_personal_iess',
        'tax': 'result_tax', 'thirteenth': 'result_thirteenth', 'fourteenth': 'result_fourteenth',
        'vacation': 'result_vacation', 'reserve_iess': 'result_reserve_iess',
        'employer_iess': 'result_employer_iess', 'employer_other': 'result_employer_other',
        'advances': 'result_advances', 'loans': 'result_loans', 'sick_iess_estimate': 'result_sick_iess',
    }

    @api.depends('result')
    def _compute_totals(self):
        for line in self:
            result=json.loads(line.result or '{}')
            for result_key,field_name in line._RESULT_FIELD_MAP.items():
                line[field_name]=result.get(result_key,0)

    @api.constrains('period_id','employee_id','partner_id','analytic_id')
    def _check_company_links(self):
        for line in self:
            if line.employee_id.company_id!=line.company_id or (line.partner_id.company_id and line.partner_id.company_id!=line.company_id) or (line.analytic_id.company_id and line.analytic_id.company_id!=line.company_id):
                raise ValidationError('Empleado, tercero y centro de costo deben pertenecer a la empresa del cierre.')

    @api.constrains('period_id','employee_id','end_date')
    def _check_exit_rules(self):
        """Un rol no puede contradecir la salida registrada del empleado (doble pago del último mes)."""
        exits=self.env['erpec.payroll.exit'].sudo()
        for line in self:
            if line.end_date and line.end_date<line.start_date:
                raise ValidationError('La fecha de salida no puede ser anterior al ingreso.')
            if line.end_date and (line.end_date.year,line.end_date.month)!=(line.period_id.year,line.period_id.month):
                raise ValidationError('La fecha de salida de la línea debe caer en el mes del período.')
            for item in exits.search([('employee_id','=',line.employee_id.id),('company_id','=',line.company_id.id),('state','in',('calculated','approved','paid'))]):
                reason=item._line_conflict(line)
                if reason:
                    raise ValidationError(reason)

    def _sick_annual_prior_days(self):
        """Días del año pagados al 50 % en cierres anteriores del mismo ejercicio (sin derecho al subsidio)."""
        self.ensure_one()
        if not self.employee_id or not self.period_id:
            return 0.0
        earlier=self.search([('employee_id','=',self.employee_id.id),('company_id','=',self.company_id.id),('id','!=',self.id),
            ('period_id.year','=',self.period_id.year),('period_id.month','<',self.period_id.month),('period_id.state','in',('closed','posted'))])
        return sum(json.loads(line.result or '{}').get('sick_days_employer50',0) for line in earlier)

    def _sick_evidence_errors(self):
        """Evidencia mínima de la licencia por enfermedad; vacío si no hay días de enfermedad."""
        self.ensure_one()
        if not self.sick_days:
            return []
        ok=lambda value:len((value or '').strip())>=3
        errors=[]
        if not ok(self.sick_certificate_ref) or not self.sick_certificate_origin:
            errors.append('Registra la referencia y el origen del certificado médico.')
        if not self.sick_eligibility or not ok(self.sick_eligibility_ref):
            errors.append('Registra la calificación del derecho al subsidio del IESS y su respaldo; la antigüedad no acredita aportaciones.')
        if self.sick_prior_days<0 or not ok(self.sick_continuity_ref):
            errors.append('Confirma los días previos del episodio y la referencia de continuidad o nuevo episodio, incluidas las recaídas.')
        if self.sick_eligibility=='eligible' and self.sick_prior_days+self.sick_days>3:
            if self.sick_certificate_origin=='private' and not ok(self.sick_validation_ref):
                errors.append('Registra la constancia de validación del IESS del certificado particular.')
            if not self.sick_iess_rate or self.sick_iess_base<=0 or not ok(self.sick_iess_ref):
                errors.append('Registra el tramo del IESS: porcentaje, base mensual promedio y referencia de la calificación.')
            if self.sick_complement_pct and not ok(self.sick_complement_ref):
                errors.append('El complemento patronal requiere respaldo contractual.')
        if self.sick_eligibility=='ineligible' and not ok(self.sick_annual_ref):
            errors.append('Registra el respaldo del saldo anual de días pagados al 50 %.')
        return errors

    def _copy_inputs(self):
        self.ensure_one()
        keys=('start_date','end_date','wage','bonus','commission','non_taxable_income','vacation_payout','sick_days','sick_eligibility','sick_eligibility_ref','sick_certificate_ref','sick_certificate_origin','sick_validation_ref','sick_prior_days','sick_continuity_ref','sick_annual_days_outside','sick_annual_ref','sick_iess_rate','sick_iess_base','sick_iess_ref','sick_complement_pct','sick_complement_ref','maternity_days','paternity_days','unpaid_leave_days','unexcused_absence_days','advances','loans','other_deductions','personal_expenses','hours_50','hours_100','night_hours','monthly_thirteenth','monthly_fourteenth','reserve_paid')
        return {key:self[key] for key in keys}

    def _non_taxable_benefits_total(self):
        """Suma de beneficios propios configurados como no gravados de impuesto a la renta
        (erpec.payroll.benefit.type.taxable=False). Es una decisión de la empresa por beneficio,
        no una verificación de este motor contra la LORTI: solo agrupa lo que la propia empresa
        ya marcó como exento. Ver RdepAnnex.action_build() para su uso como referencia cruzada
        del campo otrosIngRenGrav del RDEP."""
        self.ensure_one()
        return sum(self.benefit_line_ids.filtered(lambda item: not item.benefit_type_id.taxable).mapped('amount'))

    def _inputs(self):
        errors=self._sick_evidence_errors()
        if errors:
            raise ValueError(' '.join(errors))
        data=self._copy_inputs()
        data['start_date']=fields.Date.to_string(data['start_date'])
        data['end_date']=fields.Date.to_string(data['end_date']) if data.get('end_date') else False
        data['sick_annual_prior_days']=self._sick_annual_prior_days()+(data.get('sick_annual_days_outside') or 0)
        _entries,totals=self._resolve_advance_entries()
        data['advances']=data.get('advances',0)+totals['advances']
        data['loans']=data.get('loans',0)+totals['loans']
        # Caso 3 (DI25-03): un beneficio propio que grava impuesto a la renta puede o no aportar a
        # IESS (campo iess_contributable, decisión de la empresa, art. 14 Ley de Seguridad Social).
        # El que sí aporta se suma como bonus (grava IESS e IR, igual que antes). El que no aporta
        # sigue el mismo tratamiento que vacation_payout: grava IR, no IESS, una sola vez al año.
        taxable_iess=sum(self.benefit_line_ids.filtered(
            lambda item:item.benefit_type_id.taxable and item.benefit_type_id.iess_contributable=='SI').mapped('amount'))
        taxable_no_iess=sum(self.benefit_line_ids.filtered(
            lambda item:item.benefit_type_id.taxable and item.benefit_type_id.iess_contributable=='NO').mapped('amount'))
        non_taxable=self._non_taxable_benefits_total()
        data['bonus']=data.get('bonus',0)+taxable_iess
        data['vacation_payout']=data.get('vacation_payout',0)+taxable_no_iess
        data['non_taxable_income']=data.get('non_taxable_income',0)+non_taxable
        return data

    def _resolve_advance_entries(self):
        """Calcula cuánto de cada anticipo/préstamo APROBADO del empleado corresponde
        descontar en este período (min(saldo, cuota mensual)), a partir de la fecha de inicio
        configurada en cada uno. Función pura (no escribe nada): se usa tanto para alimentar
        _inputs() como para persistir el detalle real en action_calculate() (ver
        _sync_advance_deductions), siempre con el mismo resultado mientras no cambien los datos
        en medio. Excluye la propia cuota que esta línea ya hubiera registrado antes, para que
        recalcular un período no se autodescuente dos veces."""
        self.ensure_one()
        if not self.employee_id or not self.period_id:
            return [],{'advances':0.0,'loans':0.0}
        candidates=self.env['erpec.payroll.advance'].search([
            ('employee_id','=',self.employee_id.id),('state','=','approved')])
        period_key=(self.period_id.year,self.period_id.month)
        entries=[]
        totals={'advances':0.0,'loans':0.0}
        for advance in candidates:
            if (advance.start_year,advance.start_month)>period_key:
                continue
            already=advance.deduction_ids.filtered(lambda item,line=self:item.line_id.id==line.id)
            balance_excluding_self=advance.balance+sum(already.mapped('amount'))
            amount=min(balance_excluding_self,advance.installment_amount)
            if amount<=0:
                continue
            entries.append((advance,amount))
            totals['advances' if advance.advance_type=='anticipo' else 'loans']+=amount
        return entries,totals

    def _sync_advance_deductions(self):
        self.ensure_one()
        token={'_erpec_payroll_token':_INTERNAL}
        self.env['erpec.payroll.advance.deduction'].with_context(**token).search(
            [('line_id','=',self.id)]).unlink()
        entries,_totals=self._resolve_advance_entries()
        for advance,amount in entries:
            self.env['erpec.payroll.advance.deduction'].with_context(**token).create(
                {'advance_id':advance.id,'line_id':self.id,'amount':amount})

    approved=fields.Boolean('Novedades aprobadas')
    result=fields.Text('Desglose calculado',readonly=True)
    input_hash=fields.Char('Huella de cálculo',readonly=True)
    payslip_mail_id=fields.Many2one('mail.mail','Correo del rol de pago',readonly=True,copy=False)
    payslip_sent_date=fields.Datetime('Rol de pago enviado el',readonly=True,copy=False)
    payslip_send_error=fields.Text('Error de envío del rol de pago',readonly=True,copy=False)
    _sql_constraints=[('employee_once','unique(period_id,employee_id)','El empleado ya pertenece a este período.')]

    def _send_payslip(self):
        """Encola (no envía de inmediato) el correo del rol de pago con el PDF adjunto vía la
        plantilla `erpec_payroll.payslip_email_template` (report_template_ids la adjunta sola).
        `force_send=False` dispara únicamente la cola de correo estándar de Odoo -- sin un
        servidor SMTP saliente real configurado por el titular, el correo queda en 'outgoing' y
        nunca se transmite; no se llama `.send()` de forma explícita en ningún punto de este
        módulo. Un empleado sin correo de trabajo, o un fallo de plantilla, no bloquea el envío
        de los demás -- se registra el motivo en `payslip_send_error` para revisión manual."""
        self.ensure_one()
        template=self.env.ref('erpec_payroll.payslip_email_template',raise_if_not_found=False)
        if not template:
            _logger.warning('Falta la plantilla de correo del rol de pago. code=PAYSLIP_TEMPLATE_MISSING statusCode=500 '
                            'correlationId=%s userId=%s line=%s', uuid.uuid4(), self.env.uid, self.id)
            self.with_context(_erpec_payroll_token=_INTERNAL).write({'payslip_send_error':'Falta la plantilla de correo del rol de pago. Actualiza el módulo de nómina para restaurarla y reenvía.'})
            return
        if not self.employee_id.work_email:
            self.with_context(_erpec_payroll_token=_INTERNAL).write({'payslip_send_error':'El empleado no tiene correo electrónico de trabajo configurado.'})
            return
        try:
            mail_id=template.send_mail(self.id,force_send=False)
        except Exception as error:  # noqa: BLE001 - el render/envio de correo puede fallar de muchas formas; no debe bloquear el cierre de los demas empleados
            self.with_context(_erpec_payroll_token=_INTERNAL).write({'payslip_send_error':str(error)})
            return
        self.with_context(_erpec_payroll_token=_INTERNAL).write({'payslip_mail_id':mail_id,'payslip_sent_date':fields.Datetime.now(),'payslip_send_error':False})

    def action_resend_payslip(self):
        self.ensure_one();self.check_access('write')
        self._send_payslip()
        return True

    def _check_edit(self):
        for period in self.period_id.sorted('id'):
            period._lock()
        if any(line.period_id.state!='draft' for line in self):
            raise ValidationError('Reabre el cálculo antes de cambiar novedades o aprobaciones.')

    @api.model_create_multi
    def create(self,values_list):
        if any(set(values)&{'result','input_hash'} for values in values_list):
            raise ValidationError('El resultado solo lo genera el cálculo nativo.')
        for period in self.env['erpec.payroll.period'].browse(sorted({values['period_id'] for values in values_list})):
            period._lock()
        records=super().create(values_list);records._check_edit();return records

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            self._check_edit()
            if set(values)&{'result','input_hash'}:
                raise ValidationError('El resultado solo lo genera el cálculo nativo.')
        result=super().write(values)
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL:
            self._check_edit()
        return result

    def unlink(self):
        self._check_edit();return super().unlink()


class PayrollMove(models.Model):
    _inherit='account.move'
    # copy=False: copiar o revertir un asiento (nota de crédito, duplicar factura) no debe heredar el vínculo con la nómina.
    erpec_payroll_id=fields.Many2one('erpec.payroll.period','Cierre de nómina',readonly=True,copy=False,ondelete='restrict')
    erpec_payroll_opening_balance_id=fields.Many2one('erpec.payroll.opening.balance','Carga de saldos iniciales',readonly=True,copy=False,ondelete='restrict')

    @api.model_create_multi
    def create(self,values_list):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL and any(values.get('erpec_payroll_id') or values.get('erpec_payroll_opening_balance_id') for values in values_list):
            raise ValidationError('Genera el asiento desde el cierre de nómina o la carga de saldos iniciales.')
        return super().create(values_list)

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL and (set(values)&{'erpec_payroll_id','erpec_payroll_opening_balance_id'} or ((self.erpec_payroll_id or self.erpec_payroll_opening_balance_id) and set(values)&{'state','line_ids','date','journal_id','company_id'})):
            raise ValidationError('Corrige la nómina o el saldo inicial desde su propio origen para conservar la trazabilidad.')
        return super().write(values)

    def unlink(self):
        if self.erpec_payroll_id or self.erpec_payroll_opening_balance_id:
            raise ValidationError('Conserva los asientos vinculados al cierre de nómina o al saldo inicial.')
        return super().unlink()


class PayrollMoveLine(models.Model):
    _inherit='account.move.line'

    def write(self,values):
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL and (self.move_id.erpec_payroll_id or self.move_id.erpec_payroll_opening_balance_id) and set(values)&{'debit','credit','balance','amount_currency','currency_id','account_id','partner_id','analytic_distribution','move_id'}:
            raise ValidationError('Corrige las partidas desde el cierre de nómina o el saldo inicial.')
        return super().write(values)

    @api.model_create_multi
    def create(self,values_list):
        moves=self.env['account.move'].browse([value['move_id'] for value in values_list if value.get('move_id')])
        if self.env.context.get('_erpec_payroll_token') is not _INTERNAL and (moves.erpec_payroll_id or moves.erpec_payroll_opening_balance_id):
            raise ValidationError('No agregues partidas a un asiento de nómina o saldo inicial ya cerrado.')
        return super().create(values_list)

    def unlink(self):
        if self.move_id.erpec_payroll_id or self.move_id.erpec_payroll_opening_balance_id:
            raise ValidationError('Conserva las partidas del cierre de nómina o del saldo inicial.')
        return super().unlink()
