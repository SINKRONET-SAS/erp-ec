"""Crea la instancia local de producción con la marca del producto, separada del fundador, la demo y los pilotos.

Base, rol, copia de módulos, archivos y clave maestra son propios. No instala módulos de operador (panel comercial,
suscripciones ni cobros de la plataforma). La contraseña inicial es aleatoria y no se guarda ni se muestra:
el titular la define después con `python scripts/set-production-password.py`.

Uso (desde la raíz del repositorio, con PostgreSQL local activo):
    python scripts/create-production.py
"""
import ast
import configparser
import importlib.util
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.cache' / 'windows'
SOURCE = ROOT / '.cache' / 'odoo-community'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
INSTANCE = 'produccion'
DIRECTORY = STATE / INSTANCE
NAME = 'erpec_produccion'
PORT = 8269
URL = 'http://127.0.0.1:%d' % PORT
MODULES = ('base', 'l10n_ec', 'erpec_base', 'erpec_workspace', 'erpec_fiscal_sri', 'erpec_fiscal_withholding_sri',
           'erpec_fiscal_guide_sri', 'erpec_fiscal_ats', 'erpec_treasury', 'erpec_assets', 'erpec_field_routes',
           'erpec_data_protection', 'erpec_identity')
OPERATOR_MODULES = ('erpec_suite', 'erpec_provision', 'erpec_selfservice', 'erpec_payphone', 'erpec_deuna',
                    'erpec_checkout', 'erpec_acceptance')
# Complementos que el núcleo instala solos y que ofrecen créditos, envíos o servicios externos de pago.
VENDOR_SERVICES = ('partner_autocomplete', 'snailmail', 'sms', 'web_unsplash', 'mail_bot', 'iap')

CONFIGURE = r'''
company = env.company
company.write({'name': 'ERP EC', 'country_id': env.ref('base.ec').id})
env['account.chart.template'].try_loading('ec', company, install_demo=False)
lang = env['res.lang'].with_context(active_test=False).search([('code', '=', 'es_EC')], limit=1)
env['base.language.install'].create({'lang_ids': [(6, 0, lang.ids)], 'overwrite': False}).lang_install()
env.ref('base.user_admin').with_context(no_reset_password=True).write(
    {'login': 'admin', 'password': secrets.token_urlsafe(32), 'lang': 'es_EC', 'tz': 'America/Guayaquil'})
# Sin registro público: las cuentas se crean por invitación. El núcleo lo deja abierto por defecto.
env['ir.config_parameter'].set_param('auth_signup.invitation_scope', 'b2b')
env['ir.default'].set('res.partner', 'lang', 'es_EC')
env['ir.default'].set('res.partner', 'tz', 'America/Guayaquil')
if not env['erpec.workspace'].search_count([('company_id', '=', company.id)]):
    env['erpec.workspace'].create({'company_id': company.id})
env.cr.commit()
'''

REMOVE_SERVICES = r'''
modules = env['ir.module.module']
removable = modules.browse()
for name in CANDIDATES:
    module = modules.search([('name', '=', name), ('state', '=', 'installed')])
    if not module:
        continue
    dependents = module.downstream_dependencies()
    needed = dependents.filtered(lambda item: item.state == 'installed' and item.name not in CANDIDATES
                                 and (item.name.startswith('erpec_') or not item.auto_install))
    if needed:
        print('CONSERVADO=%s requerido por %s' % (name, ','.join(needed.mapped('name'))))
        continue
    removable |= module
print('RETIRAR=' + ','.join(removable.mapped('name')))
if removable:
    removable.button_immediate_uninstall()
'''

FINISH = r'''
env['erpec.identity']._apply()
env.cr.commit()
installed = env['ir.module.module'].search([('state', '=', 'installed')]).mapped('name')
pending = env['ir.module.module'].search_count([('state', 'in', ['to install', 'to upgrade', 'to remove'])])
templates = env['mail.template'].with_context(active_test=False, lang='es_EC').search([])
print('RESULTADO=' + json.dumps({
    'installed': sorted(installed), 'pending': pending,
    'templatesWithVendorLinks': [item.display_name for item in templates if 'odoo.com' in str(item.body_html or '')],
    'invitationSubject': env.ref('auth_signup.set_password_email').with_context(lang='es_EC').subject,
    'mailServers': env['ir.mail_server'].search_count([]),
    'users': env['res.users'].search([]).mapped('login'),
    'signupScope': env['res.users']._get_signup_invitation_scope(),
}, ensure_ascii=False))
'''


def required_addons():
    """Módulos propios solicitados y sus dependencias propias."""
    pending, found = [name for name in MODULES if name.startswith('erpec_')], set()
    while pending:
        name = pending.pop()
        if name in found:
            continue
        manifest = ast.literal_eval((ROOT / 'addons' / name / '__manifest__.py').read_text(encoding='utf-8'))
        found.add(name)
        pending.extend(item for item in manifest['depends'] if item.startswith('erpec_'))
    forbidden = found & set(OPERATOR_MODULES)
    if forbidden:
        raise RuntimeError('La selección arrastra módulos de operador: ' + ', '.join(sorted(forbidden)))
    return sorted(found)


def ensure_free():
    if DIRECTORY.exists():
        raise RuntimeError('La carpeta de producción ya existe; no se sobrescriben datos. Revisarla antes de continuar.')
    with socket.socket() as probe:
        if probe.connect_ex(('127.0.0.1', PORT)) == 0:
            raise RuntimeError('El puerto %d ya está ocupado.' % PORT)


def create_database(password):
    cluster = json.loads((STATE / 'credentials.json').read_text(encoding='utf-8'))
    connection = psycopg2.connect(host='127.0.0.1', port=55487, user='postgres', password=cluster['postgres'], dbname='postgres')
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT EXISTS(SELECT 1 FROM pg_database WHERE datname=%s) OR EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s)', [NAME, NAME])
            if cursor.fetchone()[0]:
                raise RuntimeError('La base o el rol de producción ya existen; no se reutilizan ni se eliminan.')
            cursor.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD %s NOSUPERUSER NOCREATEDB NOCREATEROLE').format(sql.Identifier(NAME)), [password])
            cursor.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(NAME), sql.Identifier(NAME)))
            cursor.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(NAME)))
    finally:
        connection.close()


def write_configuration(password):
    for module in required_addons():
        shutil.copytree(ROOT / 'addons' / module, DIRECTORY / 'addons' / module,
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    config = configparser.ConfigParser(interpolation=None)
    config['options'] = {
        'admin_passwd': secrets.token_urlsafe(32), 'db_host': '127.0.0.1', 'db_port': '55487', 'db_user': NAME,
        'db_password': password, 'db_name': NAME, 'dbfilter': '^' + NAME + '$', 'list_db': 'False',
        'http_interface': '127.0.0.1', 'http_port': str(PORT), 'proxy_mode': 'True', 'workers': '0',
        'max_cron_threads': '1', 'without_demo': 'all', 'data_dir': str(DIRECTORY / 'data'),
        'addons_path': ','.join(map(str, [SOURCE / 'addons', SOURCE / 'odoo/addons', DIRECTORY / 'addons'])),
        'logfile': str(DIRECTORY / 'odoo.log')}
    with (DIRECTORY / 'odoo.conf').open('w', encoding='utf-8', newline='\n') as handle:
        config.write(handle)


def odoo(arguments, code=None):
    command = [str(PYTHON), str(SOURCE / 'odoo-bin')]
    if code is None:
        command += ['-c', str(DIRECTORY / 'odoo.conf')] + arguments
    else:
        command += ['shell', '-c', str(DIRECTORY / 'odoo.conf'), '--no-http']
    result = subprocess.run(command, cwd=ROOT, input=code, capture_output=True, text=True, encoding='utf-8',
                            errors='replace', env={**os.environ, 'PYTHONUTF8': '1'}, timeout=1800)
    if result.returncode:
        raise RuntimeError('Falló un paso de Odoo; revisar %s' % (DIRECTORY / 'odoo.log'))
    return result.stdout


def start_and_check():
    spec = importlib.util.spec_from_file_location('produccion_supervisor', ROOT / 'scripts/supervisor-windows.py')
    supervisor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(supervisor)
    if supervisor.INSTANCES.get(INSTANCE) != PORT:
        raise RuntimeError('El supervisor no declara la instancia de producción en el puerto esperado.')
    supervisor.start(INSTANCE)
    for _attempt in range(60):
        if supervisor.healthy(PORT):
            break
        time.sleep(2)
    else:
        raise RuntimeError('La instancia no respondió tras iniciarse.')
    pages = {}
    for path in ('/web/login', '/erpec/licencias'):
        with urllib.request.urlopen(URL + path, timeout=30) as response:
            pages[path] = response.read().decode('utf-8')
    if '/erpec/licencias' not in pages['/web/login'] or re.search(r'www\.odoo\.com', pages['/web/login']):
        raise RuntimeError('La pantalla de acceso no muestra la identidad esperada.')
    if 'lgpl-3.0' not in pages['/erpec/licencias']:
        raise RuntimeError('La página de licencias no conserva el aviso de la LGPL.')


def main():
    ensure_free()
    required_addons()
    password = secrets.token_urlsafe(32)
    create_database(password)
    DIRECTORY.mkdir()
    # El supervisor no debe tocar una instalación a medias: sin esta marca, al ver el odoo.conf mataría el proceso
    # que instala (usa el mismo archivo). Si algo falla, la marca se queda para que tampoco arranque lo incompleto.
    marker = DIRECTORY / 'maintenance.json'
    marker.write_text(json.dumps({'phase': 'ID26', 'reason': 'Creación de la instancia en curso'}, ensure_ascii=False),
                      encoding='utf-8')
    write_configuration(password)
    install = ['--stop-after-init', '--no-http', '--max-cron-threads=0']
    odoo(['-i', ','.join(MODULES)] + install)
    odoo([], code='import secrets\n' + CONFIGURE)
    removal = odoo([], code='CANDIDATES = %r\n' % (VENDOR_SERVICES,) + REMOVE_SERVICES)
    for line in removal.splitlines():
        if re.match(r'^(RETIRAR|CONSERVADO)=', line):
            print(line)
    output = odoo([], code='import json\n' + FINISH)
    results = [line for line in output.splitlines() if line.startswith('RESULTADO=')]
    if len(results) != 1:
        raise RuntimeError('No se obtuvo la verificación final de la instancia.')
    report = json.loads(results[0].split('=', 1)[1])
    unexpected = sorted(set(report['installed']) & set(OPERATOR_MODULES))
    missing = sorted(set(MODULES) - set(report['installed']))
    if unexpected or missing or report['pending'] or report['templatesWithVendorLinks'] or report['signupScope'] != 'b2b':
        raise RuntimeError('La instancia no quedó como se esperaba: ' + json.dumps(
            {'operador': unexpected, 'faltan': missing, 'pendientes': report['pending'],
             'plantillas': report['templatesWithVendorLinks'], 'registro': report['signupScope']}, ensure_ascii=False))
    start_and_check()
    summary = {'instance': INSTANCE, 'database': NAME, 'url': URL, 'modules': report['installed'],
               'invitationSubject': report['invitationSubject'], 'mailServers': report['mailServers'],
               'users': report['users'], 'signupScope': report['signupScope']}
    text = json.dumps(summary, ensure_ascii=False, indent=2) + '\n'
    (DIRECTORY / 'initialized.json').write_text(text, encoding='utf-8')
    marker.unlink()
    print(text)
    print('Instancia creada. Define la contraseña del administrador con: python scripts/set-production-password.py')


if __name__ == '__main__':
    sys.exit(main())
