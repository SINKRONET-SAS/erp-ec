"""Datos, agregador anual y XML de vista previa para el anexo RDEP del SRI.

Cubre los campos de datRetRelDepTyp del Esquema RDEP 2023.xsd (SRI), fuente
primaria descargada y leída el 13-09-2026 (addons/erpec_payroll/xsd/
Esquema_RDEP_2023.xsd). El significado de cada campo proviene, en este orden
de confianza: (1) la hoja TABLAS del catálogo RDEP vigente (aportado por el
titular el 22-09-2026, addons/erpec_payroll/reference/Catalogo_RDEP_2024.xlsx),
(2) la propia documentación XSD, (3) el Instructivo del Formulario 107 del SRI
(mismo concepto de retención, per relación de dependencia) y (4) el nombre
literal del campo cuando ninguna fuente lo documenta explícitamente — estos
últimos quedan marcados en el código y en docs/ALCANCE_ATS_RDEP.md. El
catálogo corrigió, el 22-09-2026, un intercambio entre `otrosIngRenGrav`
(«otros ingresos que no constituyen renta gravada», dentro de esta misma
relación) e `intGrabGen` («ingresos gravados generados con otros
empleadores»): el segundo, no el primero, es el que usa D8. No se inventan
catálogos ni fórmulas legales.

Acumula los flujos contabilizados del motor mensual. Aplica annual_income_tax
a la base efectiva y gastos declarados del año; no copia proyecciones de un mes.
Las exenciones y regímenes sin oráculo aprobado impiden generar el XML. Los campos que el motor no puede calcular
(participación de utilidades, salario digno, ingresos/aportes con otros
empleadores, impuesto asumido por el empleador y deducciones desglosadas de
gastos personales) se capturan como novedades explícitas del período, igual
que wage/bonus/commission ya se capturan hoy; no se completan con ceros
salvo que el responsable de nómina realmente los declare así.

No genera un anexo homologado ni presentado ante el SRI: la vista previa XML
se valida contra el esquema oficial descargado, pero no hay firma, envío ni
autoridad SRI involucrados.

`deducEducartcult` corresponde a la categoría "Educación, arte y cultura"
que el SRI usa desde la reforma tributaria de 2023 para agrupar en una sola
categoría lo que antes eran gastos de educación y de arte/cultura por
separado. Confirmado directamente por el Boletín NAC-COM-26-006 del SRI
(06-02-2026), que lista "alimentación, educación, arte y cultura, salud,
vestimenta, vivienda y turismo nacional" como los rubros vigentes para la
proyección de gastos personales 2026. Los campos legados `deducEduca`/
`deducArtycult` (opcionales en el esquema) ya no se usan para períodos
corrientes y se omiten en la vista previa.

`benGalpg` corresponde al Régimen Especial de la Provincia de Galápagos
(LOREG). El mismo Boletín NAC-COM-26-006 confirma que, para el ejercicio
fiscal 2026, "en Galápagos el cálculo se ajusta con el Índice de Precios al
Consumidor Especial (IPCEG) de 1,803" sobre el tope de gastos personales.
Esto es vigente y activo para 2026, no derogado: una resolución anterior
específica de Galápagos (NAC-DGERCGC16-00000443, 2016) fue derogada en 2021
(NAC-DGERCGC21-00000049), pero el ajuste por IPCEG documentado en el
boletín de 2026 es el mecanismo actualmente vigente. El campo se declara
explícitamente por empleado ("NO" por defecto para quienes no tributan en
Galápagos) porque el ERP no determina automáticamente la residencia fiscal
del empleado en el régimen especial.

Importante: desde la reforma de 2023 el SRI ya NO aplica un tope individual
por categoría de gasto personal (el Instructivo del Formulario 107, de
origen anterior a esa reforma, describía topes por categoría que ya no
rigen). El tope vigente es único y total, expresado en canastas básicas
familiares (CBF) según las cargas familiares del empleado (7 canastas sin
cargas, hasta 20 con 5 o más), multiplicado por el factor IPCEG en
Galápagos. `parameters['expense_limit']` de la política de nómina ya
representa ese tope de 0 cargas (verificado: 5752.60 = 7 × 821.80, CBF de
enero de 2026); `erpec_payroll.engine.personal_expense_cap` es la única
implementación de esta regla, y tanto el cálculo mensual (`engine.calculate`,
vía `Line._inputs` que agrega `dependents_count`/`galapagos` del empleado) como
este agregador anual la reutilizan sin duplicarla.
"""
import json
import unicodedata
from calendar import monthrange
from datetime import date
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from .engine import personal_expense_cap, resolve_exemption_claims, resolve_special_expense

SPECIAL_EXPENSE = [('none', 'General · según cargas'), ('holder', '100 canastas · titular'), ('dependent', '100 canastas · carga familiar')]
DISABILITY_TYPES = [
    ('00', '00 · Sin dato (solo válido para períodos anteriores a 2013)'),
    ('01', '01 · No aplica'),
    ('02', '02 · Trabajador con discapacidad'),
    ('03', '03 · Actúa como sustituto de una persona con discapacidad'),
    ('04', '04 · Cónyuge, pareja en unión de hecho o hijo con discapacidad bajo su cuidado (derogado desde el período 2024)'),
]
DISABILITY_ID_TYPES = [('C', 'C · Cédula'), ('P', 'P · Pasaporte'), ('E', 'E · Extranjero'), ('N', 'N · No aplica')]
ID_TYPES = [('C', 'C · Cédula'), ('P', 'P · Pasaporte'), ('E', 'E · Extranjero')]
TREATY_APPLIES = [('SI', 'SI'), ('NO', 'NO'), ('NA', 'NA'), ('SD', 'SD · Sin dato')]
# residenciaTrab (resciTyp): el esquema solo documenta "Codigo de residencia del
# trabajador", sin describir 00/01/02; se listan como códigos crudos.
FISCAL_RESIDENCE = [('00', '00'), ('01', '01'), ('02', '02')]
BEN_GALPG = [('SI', 'SI'), ('NO', 'NO')]

RDEP_FLOW_KEYS = ('gross', 'salary', 'overtime', 'thirteenth', 'fourteenth', 'reserve_iess', 'personal_iess', 'tax', 'base', 'vacation_payout', 'employer_assumed_tax')
RDEP_LINE_INPUT_KEYS = (
    'annual_profit_sharing', 'decent_wage_compensation', 'other_employer_taxable_income',
    'other_employer_iess', 'other_employer_withheld_tax',
    'other_general_interest_income', 'expense_housing', 'expense_health', 'expense_education',
    'expense_food', 'expense_clothing', 'expense_art_culture', 'expense_tourism',
)
# vacation_payout y employer_assumed_tax viajan en RDEP_FLOW_KEYS (no en RDEP_LINE_INPUT_KEYS):
# ambos los completa engine.calculate() más allá de lo que el usuario escribe en la línea (caso 3
# y caso 11, DI25-03: beneficios propios sin aporte a IESS, e impuesto asumido resuelto por
# bisección contra la tabla progresiva), así que solo el resultado inmutable de cada período
# (result['vacation_payout']/result['employer_assumed_tax']) refleja el total real; sumar el
# campo crudo de la línea lo subestimaría. El campo crudo `employer_assumed_tax` de la línea sigue
# existiendo como entrada manual (Line._copy_inputs lo agrega aparte) para quien ya conoce el
# valor exacto sin usar net_income_target.
EXPENSE_CATEGORY_KEYS = ('expense_housing', 'expense_health', 'expense_education', 'expense_art_culture', 'expense_food', 'expense_clothing', 'expense_tourism')
# Boletín NAC-COM-26-006 (SRI, 06-02-2026) y fuentes tributarias consistentes con él:
# desde la reforma de 2023 ya NO hay tope individual por categoría de gasto personal.
# Hay un solo tope anual total, expresado en canastas básicas familiares (CBF) de enero
# del año, que crece según las cargas familiares del contribuyente, y que se multiplica
# por el Índice de Precios al Consumidor Especial de Galápagos (IPCEG) para quienes
# tributan en ese régimen. La constante y el cálculo viven en erpec_payroll.engine
# (personal_expense_cap), reutilizados aquí sin duplicarlos: el motor mensual ya los
# aplica sobre expense_limit (engine.calculate) y el agregador RDEP los reutiliza
# para validar el mismo tope sobre el total anual declarado.


def _basic_fraction(policy):
    params = json.loads(policy.parameters)
    brackets = [bracket for bracket in params['tax_brackets'] if bracket['from'] == 0]
    return brackets[0]['to']


def _personal_expense_cap(policy, dependents_count, galapagos, special_expense=False):
    expense_limit = json.loads(policy.parameters)['expense_limit']
    return float(personal_expense_cap(expense_limit, dependents_count, galapagos, special_expense=special_expense))


def _ascii_name(value):
    # apeNombreTyp del esquema RDEP exige [A-Za-z\s]{2,100}; sin tildes ni Ñ.
    # Se transcribe el nombre real sin acentos solo para este XML; no se
    # modifica el nombre almacenado en hr.employee.
    normalized = unicodedata.normalize('NFKD', value or '')
    stripped = ''.join(ch for ch in normalized if not unicodedata.combining(ch))
    return ''.join(ch if ch.isalpha() or ch.isspace() else ' ' for ch in stripped).strip() or 'S N'


def _split_name(value):
    words = (value or '').split()
    if len(words) < 2:
        return _ascii_name(value), _ascii_name(value)
    half = (len(words) + 1) // 2
    return _ascii_name(' '.join(words[:half])), _ascii_name(' '.join(words[half:]))


class Company(models.Model):
    _inherit = 'res.company'
    ec_rdep_employer_type = fields.Selection(
        [('PRIVADO_MIXTO', 'PRIVADO_MIXTO'), ('PUBLICO', 'PUBLICO')],
        string='Tipo de empleador (RDEP)',
        help='Campo tipoEmpleador del Esquema RDEP 2023.xsd del SRI.')
    ec_rdep_social_security_entity = fields.Selection(
        [('IESS', 'IESS'), ('ISSFA_ISSPOL', 'ISSFA_ISSPOL')],
        string='Ente de seguridad social (RDEP)',
        help='Campo enteSegSocial del Esquema RDEP 2023.xsd del SRI.')


class Employee(models.Model):
    _inherit = 'hr.employee'

    ec_payroll_line_count = fields.Integer(string='Roles de Pago', compute='_compute_payroll_counts')
    ec_benefit_summary_count = fields.Integer(string='Décimos y Beneficios', compute='_compute_payroll_counts')
    ec_advance_count = fields.Integer(string='Anticipos / Préstamos', compute='_compute_payroll_counts')

    def _compute_payroll_counts(self):
        line_data = self.env['erpec.payroll.line'].read_group([('employee_id', 'in', self.ids)], ['employee_id'], ['employee_id'])
        line_map = {d['employee_id'][0]: d['employee_id_count'] for d in line_data}
        benefit_data = self.env['erpec.payroll.benefit.summary.line'].read_group([('employee_id', 'in', self.ids)], ['employee_id'], ['employee_id'])
        benefit_map = {d['employee_id'][0]: d['employee_id_count'] for d in benefit_data}
        advance_data = self.env['erpec.payroll.advance'].read_group([('employee_id', 'in', self.ids)], ['employee_id'], ['employee_id'])
        advance_map = {d['employee_id'][0]: d['employee_id_count'] for d in advance_data}
        for emp in self:
            emp.ec_payroll_line_count = line_map.get(emp.id, 0)
            emp.ec_benefit_summary_count = benefit_map.get(emp.id, 0)
            emp.ec_advance_count = advance_map.get(emp.id, 0)

    def action_view_payroll_lines(self):
        self.ensure_one()
        return {
            'name': 'Roles de Pago',
            'type': 'ir.actions.act_window',
            'res_model': 'erpec.payroll.line',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    def action_view_benefits(self):
        self.ensure_one()
        return {
            'name': 'Décimos y Beneficios',
            'type': 'ir.actions.act_window',
            'res_model': 'erpec.payroll.benefit.summary.line',
            'view_mode': 'list',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    def action_view_advances(self):
        self.ensure_one()
        return {
            'name': 'Anticipos y Préstamos',
            'type': 'ir.actions.act_window',
            'res_model': 'erpec.payroll.advance',
            'view_mode': 'list,form',
            'domain': [('employee_id', '=', self.id)],
            'context': {'default_employee_id': self.id},
        }

    ec_rdep_disability_type = fields.Selection(
        DISABILITY_TYPES, string='Discapacidad (RDEP)',
        help='Campo discapTyp; códigos y descripciones tomados de la hoja TABLAS del catálogo RDEP vigente '
             '(docs/evidencias/Catálogo vigente para el ejercicio fiscal 2024.xlsx), no del orden que trae la anotación del XSD.')
    ec_rdep_disability_percentage = fields.Integer('Porcentaje de discapacidad (RDEP)')
    ec_rdep_disability_id_type = fields.Selection(DISABILITY_ID_TYPES, string='Identificación del titular de la discapacidad (RDEP)')
    ec_rdep_disability_id = fields.Char('Número de identificación del titular de la discapacidad (RDEP)')
    ec_rdep_dependents_count = fields.Integer(
        'Cargas para rebaja de gastos personales (RDEP)',
        help='Campo numCargRebGastPers del esquema SRI; admite de 0 a 5.')
    ec_rdep_treaty_applies = fields.Selection(TREATY_APPLIES, string='Aplica convenio doble imposición (RDEP)')
    ec_rdep_id_type = fields.Selection(ID_TYPES, string='Tipo de identificación (RDEP)', help='Campo tipIdRet del esquema SRI.')
    ec_rdep_fiscal_residence = fields.Selection(
        FISCAL_RESIDENCE, string='Código de residencia (RDEP)',
        help='Campo residenciaTrab del esquema SRI; el esquema no documenta el significado de cada código, confirmar con la ficha técnica antes de usar.')
    ec_rdep_residence_country = fields.Char(
        'País de residencia (RDEP)', default='593',
        help='Campo paisResidencia: código SRI de 3 dígitos. 593 = Ecuador. Catálogo completo de países en addons/erpec_fiscal_native/ats_catalog.py (COUNTRY_CODES).')
    ec_rdep_ben_galpg = fields.Selection(
        BEN_GALPG, string='Beneficiario Régimen Especial de Galápagos (RDEP)', default='NO',
        help='Campo benGalpg del esquema SRI: indica si el empleado tributa bajo el Régimen Especial de la Provincia de Galápagos (LOREG). Confirmado vigente para 2026 por el Boletín NAC-COM-26-006 del SRI (06-02-2026): en Galápagos, el tope de gastos personales se multiplica por el Índice de Precios al Consumidor Especial de Galápagos (IPCEG), 1.803. Desde la Reforma a la LOREG (criterio del titular, 23-09-2026) el mismo factor IPCEG unificó el incremento salarial de Galápagos (antes 75%/100% fijo): marcar SI también escala el salario (`wage`, declarado como salario de referencia continental) por 1.803 antes de calcular IESS, décimos, vacaciones y fondo de reserva; el empleado tributa con la misma tabla progresiva sobre esa base ya escalada. No cubre derechos adquiridos de empleados anteriores a la reforma con el 75 %/100 % fijo: para ellos se declara el salario congelado directamente y se deja este campo en "NO". "NO" es el valor por defecto para empleados fuera de Galápagos.')
    ec_rdep_establishment = fields.Char('Establecimiento (RDEP)', help='Campo estab: 3 dígitos, código de establecimiento del RUC donde trabaja el empleado.')
    # Acreditación de exenciones personales (LRTI art. 9 num. 12; Reglamento LRTI arts. 49-50).
    # Se guarda solo la referencia del documento, nunca su contenido médico.
    ec_rdep_exemption_year = fields.Integer(
        'Año de la acreditación de exención', groups='erpec_payroll.group_payroll_manager',
        help='Ejercicio fiscal para el que se entregó el documento de edad o discapacidad. Sin coincidir con el año del cálculo no se aplica la exención.')
    ec_rdep_exemption_ref = fields.Char(
        'Referencia del documento de exención', groups='erpec_payroll.group_payroll_manager',
        help='Número o código del documento entregado; no registrar diagnósticos ni copias del documento.')
    ec_rdep_exemption_date = fields.Date(
        'Fecha de entrega al empleador', groups='erpec_payroll.group_payroll_manager',
        help='El Reglamento LRTI, art. 50, fija el 15 de enero del ejercicio. Una entrega posterior requiere regularización documentada y ajuste futuro; no permite reabrir nóminas contabilizadas.')
    ec_rdep_exemption_months = fields.Integer(
        'Meses de ejercicio como sustituto', default=12, groups='erpec_payroll.group_payroll_manager',
        help='Solo para el tipo 02 (sustituto): proporción del año en que ejerció esa calidad.')
    ec_rdep_special_expense = fields.Selection(
        SPECIAL_EXPENSE, string='Tope de gastos personales', default='none',
        groups='erpec_payroll.group_payroll_manager',
        help='100 canastas por discapacidad o enfermedad catastrófica, rara o huérfana del contribuyente o de una carga. La referencia aislada no lo habilita: requiere acreditación verificable y validación del vínculo.')
    ec_rdep_special_expense_year = fields.Integer('Año del documento del tope especial', groups='erpec_payroll.group_payroll_manager')
    ec_rdep_special_expense_ref = fields.Char('Referencia del documento del tope especial', groups='erpec_payroll.group_payroll_manager')

    def _rdep_personal_status(self, year, as_of=None):
        """Exenciones y tope especial acreditados para el año, con sus incidencias y avisos.

        `as_of` es el fin del período que se calcula; sirve para saber si una regularización verificada (D2) ya surte efecto.
        Sin fecha rige el cierre del ejercicio."""
        self.ensure_one()
        regularized = self.env['erpec.payroll.exemption.regularization'].sudo().standing(self, year, as_of)
        claims, issues, notes = resolve_exemption_claims(
            year, self.birthday, self.ec_rdep_disability_type, self.ec_rdep_disability_percentage,
            self.ec_rdep_disability_id_type, self.ec_rdep_disability_id, self.ec_rdep_exemption_year,
            self.ec_rdep_exemption_ref, self.ec_rdep_exemption_date, self.ec_rdep_exemption_months, regularized=regularized)
        special, special_issues = resolve_special_expense(
            year, self.ec_rdep_special_expense, self.ec_rdep_special_expense_year,
            self.ec_rdep_special_expense_ref, self.ec_rdep_dependents_count)
        return {'claims': claims, 'special_expense': special, 'issues': issues+special_issues, 'notes': notes}

    @api.constrains('ec_rdep_exemption_months')
    def _check_ec_rdep_exemption_months(self):
        for employee in self:
            if not 1 <= employee.ec_rdep_exemption_months <= 12:
                raise ValidationError('Los meses de ejercicio como sustituto van de 1 a 12.')

    @api.constrains('ec_rdep_disability_percentage')
    def _check_ec_rdep_disability_percentage(self):
        for employee in self:
            if employee.ec_rdep_disability_percentage and not 0 <= employee.ec_rdep_disability_percentage <= 100:
                raise ValidationError('El porcentaje de discapacidad del RDEP debe estar entre 0 y 100.')

    @api.constrains('ec_rdep_dependents_count')
    def _check_ec_rdep_dependents_count(self):
        for employee in self:
            if employee.ec_rdep_dependents_count and not 0 <= employee.ec_rdep_dependents_count <= 5:
                raise ValidationError('Las cargas para rebaja de gastos personales del RDEP van de 0 a 5.')

    @api.constrains('ec_rdep_establishment')
    def _check_ec_rdep_establishment(self):
        for employee in self:
            if employee.ec_rdep_establishment and not (len(employee.ec_rdep_establishment) == 3 and employee.ec_rdep_establishment.isdigit()):
                raise ValidationError('El establecimiento del RDEP debe tener 3 dígitos.')

    @api.constrains('ec_rdep_residence_country')
    def _check_ec_rdep_residence_country(self):
        for employee in self:
            if employee.ec_rdep_residence_country and not (len(employee.ec_rdep_residence_country) == 3 and employee.ec_rdep_residence_country.isdigit()):
                raise ValidationError('El país de residencia del RDEP debe ser un código SRI de 3 dígitos (593 = Ecuador).')


class Line(models.Model):
    _inherit = 'erpec.payroll.line'
    annual_profit_sharing = fields.Float('Participación de utilidades del año (RDEP)', help='Campo partUtil. Valor real distribuido, no calculado por este motor: la utilidad depende del resultado anual de la empresa.')
    decent_wage_compensation = fields.Float('Compensación salario digno (RDEP)', help='Campo salarioDigno. Compensación real pagada, no calculada por este motor.')
    other_employer_taxable_income = fields.Float('Ingresos gravados con otros empleadores (RDEP)', help='Campo intGrabGen (hoja TABLAS del catálogo RDEP vigente: «Ingresos gravados generados con otros empleadores»). Declarado por el empleado con base en su F107 anterior.')
    other_employer_iess = fields.Float('Aporte IESS con otros empleadores (RDEP)', help='Campo aporPerIessConOtrosEmpls.')
    other_employer_withheld_tax = fields.Float('Impuesto asumido/retenido por otros empleadores (RDEP)', help='Campo valRetAsuOtrosEmpls.')
    employer_assumed_tax = fields.Float('Impuesto a la renta asumido por este empleador (RDEP)', help='Campos impRentEmpl/valImpAsuEsteEmpl; solo aplica a contratos de ingreso neto (casillero 381 del F107). Entrada manual para quien ya conoce el valor exacto; si se usa net_income_target, el motor calcula y suma su propio impuesto asumido por bisección contra la tabla progresiva.')
    net_income_target = fields.Float('Neto mensual garantizado (contrato de ingreso neto)', help='Caso 11 (DI25-03): neto adicional que el contrato garantiza libre de impuesto a la renta cada mes (casillero 381 F107). El motor resuelve por bisección, contra la tabla progresiva vigente, el impuesto que el empleador debe asumir para que ese neto llegue íntegro al trabajador; no pasa por IESS ni por la retención mensual del trabajador.')
    other_general_interest_income = fields.Float('Otros ingresos que no constituyen renta gravada (RDEP)', help='Campo otrosIngRenGrav (hoja TABLAS del catálogo RDEP vigente: «Otros ingresos en relación de dependencia que no constituyen renta gravada ni materia gravada de IESS»); no es de otro empleador ni de 13/14/fondo de reserva/salario digno, que ya tienen sus propios campos. Manual: el motor no lo calcula. Verificado el 24-09-2026 contra el texto primario del SRI: la LORTI, Art. 9, exonera aquí concretamente los viáticos, gastos de viaje/hospedaje/alimentación documentados (num. 11) y la bonificación de desahucio e indemnización por despido intempestivo dentro de los límites del Código del Trabajo (num. (3) agregado por la Ley s/n, R.O. 242-3S). Un beneficio marcado "No grava impuesto a la renta" en Beneficios propios (Nómina > Configuración) no cae aquí automáticamente por eso solo: esa marca decide IESS/renta según el art. 14 de la Ley de Seguridad Social, una ley distinta con su propia lista (alimentación, atención médica, seguros, ropa/herramientas de trabajo); no se asume que lo exento de IESS también esté exento de renta sin verificarlo caso por caso. El total ya excluido de la base por esos beneficios se muestra como referencia cruzada en el agregado anual (campo "Referencia: beneficios marcados sin renta").')
    expense_housing = fields.Float('Gastos personales · vivienda (RDEP)', help='Campo deducVivienda. No tiene tope individual; el tope es único y total (ver la categoría "Educación, arte y cultura" para la referencia normativa completa).')
    expense_health = fields.Float('Gastos personales · salud (RDEP)', help='Campo deducSalud. No tiene tope individual; comparte el tope único y total con las demás categorías.')
    expense_education = fields.Float('Gastos personales · educación (RDEP)', help='Parte de la categoría "Educación, arte y cultura" (campo deducEducartcult); se suma con expense_art_culture. Desde la reforma de 2023 no hay tope por categoría: el Boletín NAC-COM-26-006 del SRI fija un tope único anual según cargas familiares (7 a 20 canastas básicas familiares), multiplicado por 1.803 en Galápagos (IPCEG).')
    expense_food = fields.Float('Gastos personales · alimentación (RDEP)', help='Campo deducAliement. No tiene tope individual; comparte el tope único y total con las demás categorías.')
    expense_clothing = fields.Float('Gastos personales · vestimenta (RDEP)', help='Campo deducVestim. No tiene tope individual; comparte el tope único y total con las demás categorías.')
    expense_art_culture = fields.Float('Gastos personales · arte y cultura (RDEP)', help='Parte de la categoría "Educación, arte y cultura" (campo deducEducartcult); se suma con expense_education. Ver esa ayuda para el tope único total vigente.')
    expense_tourism = fields.Float('Gastos personales · turismo nacional (RDEP)', help='Campo deduccionTurismo. No tiene tope individual; comparte el tope único y total con las demás categorías.')

    def _copy_inputs(self):
        values = super()._copy_inputs()
        values.update({key: self[key] for key in RDEP_LINE_INPUT_KEYS})
        # employer_assumed_tax/net_income_target no van en RDEP_LINE_INPUT_KEYS (ver la nota junto
        # a esa tupla): igual deben llegar como entrada a engine.calculate(), así que se copian aparte.
        values['employer_assumed_tax'] = self.employer_assumed_tax
        values['net_income_target'] = self.net_income_target
        return values

    def _inputs(self):
        # Solo para calculate(): dependents_count/galapagos no son campos de
        # erpec.payroll.line (vienen del empleado), así que no pueden ir en
        # _copy_inputs(), que además se usa para duplicar la línea en
        # action_correct(). Sin esto, engine.calculate() no podía escalar el
        # tope de gastos personales por cargas familiares ni por Galápagos.
        data = super()._inputs()
        data['dependents_count'] = self.employee_id.ec_rdep_dependents_count
        data['galapagos'] = self.employee_id.ec_rdep_ben_galpg or 'NO'
        # Caso 11 (DI25-03): convenio de doble imposición registrado para el país de residencia
        # del empleado, si existe (erpec.payroll.tax.treaty). Sin convenio registrado, el motor
        # no aplica ningún mecanismo especial y tax_controls.py bloquea el cierre.
        if self.employee_id.ec_rdep_treaty_applies == 'SI':
            treaty = self.env['erpec.payroll.tax.treaty'].sudo().for_employee(self.employee_id)
            if treaty:
                data['treaty_mechanism'] = treaty.mechanism
                data['treaty_rate'] = treaty.rate
        # Solo lo acreditado para el año del período; lo inconsistente no se aplica y el anexo lo bloquea.
        period_end = date(self.period_id.year, self.period_id.month, monthrange(self.period_id.year, self.period_id.month)[1])
        status = self.employee_id.sudo()._rdep_personal_status(self.period_id.year, period_end)
        data['exemptions'] = status['claims']
        data['special_expense'] = status['special_expense']
        return data

    @api.constrains(*RDEP_LINE_INPUT_KEYS)
    def _check_rdep_inputs_not_negative(self):
        for line in self:
            if any(line[key] < 0 for key in RDEP_LINE_INPUT_KEYS):
                raise ValidationError('Las novedades del RDEP deben ser no negativas.')

    @api.constrains(*EXPENSE_CATEGORY_KEYS)
    def _check_expense_caps(self):
        # Boletín NAC-COM-26-006 (SRI): un solo tope anual total según cargas
        # familiares, no un tope por categoría (ver constante DEPENDENTS_BASKETS).
        for line in self:
            total = sum(line[key] for key in EXPENSE_CATEGORY_KEYS)
            special = line.employee_id.sudo()._rdep_personal_status(line.period_id.year)['special_expense']
            cap = _personal_expense_cap(line.period_id.policy_id, line.employee_id.ec_rdep_dependents_count, line.employee_id.ec_rdep_ben_galpg, special)
            if total > cap:
                raise ValidationError('El total de gastos personales (%.2f) supera el tope anual (%.2f) según las cargas familiares declaradas.' % (total, cap))
