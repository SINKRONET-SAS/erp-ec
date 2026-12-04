"""Instala o actualiza en el fundador los módulos de un plan: ensayo aislado y aplicación con respaldo.

Planes: DEUEC26 (canal DEUNA, predeterminado), DCI26 (cobros externos y DEUNA para facturas) y CAL26 (solo actualización).

--rehearse  Respalda la base del fundador, la restaura en una base temporal, instala y actualiza allí, compara los
            asientos contables antes y después, elimina la copia y registra la evidencia. No toca el fundador.
--apply     Exige un ensayo aprobado sobre el mismo código. Pone el fundador en mantenimiento, lo detiene, respalda
            (base, filestore, clave y configuración), actualiza todos los erpec_* instalados, instala los módulos
            nuevos, comprueba el desfase de esquema, lo reinicia y verifica por RPC y HTTP.

Uso (desde la raíz):
    .venv/Scripts/python.exe scripts/install-deuna.py --plan DCI26 --rehearse
    .venv/Scripts/python.exe scripts/install-deuna.py --plan DCI26 --apply
Reversión: scripts/restore-cm28-instance.py --report <informe de --apply>; sin --apply solo valida el respaldo.
"""
import argparse
import configparser
import hashlib
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
import xmlrpc.client
from pathlib import Path

import psutil
import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.cache' / 'windows'
PYTHON = ROOT / '.venv' / 'Scripts' / 'python.exe'
ODOO = ROOT / '.cache' / 'odoo-community' / 'odoo-bin'
PG = Path('C:/Program Files/PostgreSQL/17/bin')
INSTANCE = 'fundador'
COUNT_TABLES = ('account_move', 'account_move_line', 'account_account', 'res_partner', 'ir_attachment')
# `baseline`: código previo al plan, que se guarda en el respaldo para poder revertir también el código.
PLANS = {
    'DEUEC26': {'modules': ['erpec_deuna', 'erpec_selfservice_deuna'], 'baseline': '2b5387a', 'slug': 'deuna',
                'menus': ('Configurar DEUNA', 'Pagos DEUNA'), 'reason': 'Instalación DEUNA con respaldo'},
    'DCI26': {'modules': ['erpec_checkout', 'erpec_deuna_invoice'], 'baseline': '8adf18e', 'slug': 'dci26',
              'menus': ('Aplicaciones integradas', 'Checkouts externos'), 'reason': 'Instalación de cobros externos con respaldo'},
    'CAL26': {'modules': [], 'baseline': '06f2e92', 'slug': 'cal26', 'menus': (), 'reason': 'Actualización de dependencias y módulos con respaldo'},
}
PLAN = 'DEUEC26'


def plan():
    return PLANS[PLAN]


def evidence_dir():
    return ROOT / 'docs' / 'evidencias' / PLAN


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_json(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    assert text.encode('utf-8').decode('utf-8') == text
    path.write_text(text, encoding='utf-8', newline='\n')


def options():
    parser = configparser.ConfigParser(interpolation=None)
    if not parser.read(STATE / INSTANCE / 'odoo.conf', encoding='utf-8'):
        raise RuntimeError('No existe la instancia ' + INSTANCE)
    return parser['options']


def postgres_password():
    return json.loads((STATE / 'credentials.json').read_text(encoding='utf-8'))['postgres']


def connect(database, password):
    return psycopg2.connect(host='127.0.0.1', port=55487, user='postgres', password=password, dbname=database)


def module_hashes():
    return {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for module in sorted((ROOT / 'addons').glob('erpec_*'))
            for path in module.rglob('*') if path.is_file() and path.suffix in ('.py', '.xml', '.csv') and '__pycache__' not in path.parts}


def snapshot(database, password):
    """Conteos y suma de importes de los asientos: debe ser idéntica antes y después de actualizar."""
    connection = connect(database, password)
    try:
        cursor = connection.cursor()
        data = {}
        for table in COUNT_TABLES:
            cursor.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier(table)))
            data[table] = cursor.fetchone()[0]
        cursor.execute('SELECT coalesce(sum(amount_total_signed),0)::text, coalesce(sum(id),0) FROM account_move')
        data['account_move_total'], data['account_move_id_sum'] = cursor.fetchone()
        cursor.execute("SELECT name, state FROM ir_module_module WHERE name = ANY(%s) ORDER BY name", [plan()['modules']])
        data['new_modules'] = {name: state for name, state in cursor.fetchall()}
        cursor.execute("SELECT name FROM ir_module_module WHERE state='installed' AND name LIKE 'erpec\\_%%' ORDER BY name")
        data['installed_erpec'] = [row[0] for row in cursor.fetchall()]
        return data
    finally:
        connection.close()


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def rehearse():
    opts, password = options(), postgres_password()
    stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
    work = STATE / 'backups' / (plan()['slug'] + '-rehearsal-' + stamp)
    work.mkdir(parents=True, exist_ok=False)
    database = 'erpec_%s_rehearsal_%s' % (plan()['slug'], uuid.uuid4().hex[:8])
    env = {**os.environ, 'PGPASSWORD': password, 'PYTHONUTF8': '1'}
    before = snapshot(opts['db_name'], password)
    dump = work / 'fundador.dump'
    subprocess.run([str(PG / 'pg_dump.exe'), '-h', '127.0.0.1', '-p', '55487', '-U', 'postgres', '-Fc', '-f', str(dump), opts['db_name']],
                   env=env, check=True)
    admin = connect('postgres', password)
    admin.autocommit = True
    cursor = admin.cursor()
    cursor.execute(sql.SQL('CREATE DATABASE {} OWNER {} TEMPLATE template0').format(sql.Identifier(database), sql.Identifier(opts['db_user'])))
    report = {'phase': PLAN + '-S1', 'mode': 'rehearsal', 'database': database, 'dropped': False, 'passed': False,
              'scope': 'Copia aislada del fundador; no se modifica el fundador ni se envían operaciones externas',
              'newModules': plan()['modules'], 'moduleHashes': module_hashes(), 'before': before}
    try:
        subprocess.run([str(PG / 'pg_restore.exe'), '-h', '127.0.0.1', '-p', '55487', '-U', 'postgres', '--no-owner', '--no-privileges',
                        '--role', opts['db_user'], '-d', database, str(dump)], env=env, check=True)
        # El filestore se copia para que las lecturas de adjuntos del ensayo sean las reales.
        source_store = Path(opts['data_dir']).resolve() / 'filestore' / opts['db_name']
        if source_store.is_dir():
            shutil.copytree(source_store, work / 'data' / 'filestore' / database)
        log = work / 'upgrade.log'
        command = [str(PYTHON), str(ODOO), '-c', str(STATE / INSTANCE / 'odoo.conf'), '-d', database, '--db-filter', '^' + database + '$',
                   '--data-dir', str(work / 'data'), '-u', ','.join(before['installed_erpec']), *install_arguments(),
                   '--stop-after-init', '--no-http', '--max-cron-threads=0', '--http-port', str(free_port()), '--logfile', str(log)]
        result = subprocess.run(command, env=env)
        text = log.read_text(encoding='utf-8', errors='replace') if log.exists() else ''
        problems = [line for line in text.splitlines() if ' ERROR ' in line or ' CRITICAL ' in line or 'Traceback' in line]
        after = snapshot(database, password)
        same = all(before[key] == after[key] for key in (*COUNT_TABLES, 'account_move_total', 'account_move_id_sum'))
        menus_ok = False
        connection = connect(database, password)
        try:
            cur = connection.cursor()
            menus = list(plan()['menus'])
            cur.execute("SELECT count(DISTINCT coalesce(name->>'es_EC', name->>'en_US')) FROM ir_ui_menu "
                        "WHERE name->>'es_EC' = ANY(%s) OR name->>'en_US' = ANY(%s)", [menus, menus])
            menus_ok = cur.fetchone()[0] == len(menus)
        finally:
            connection.close()
        report.update(after=after, exitCode=result.returncode, logLines=len(text.splitlines()), problemLines=problems[:10],
                      accountingUnchanged=same, menusPresent=menus_ok,
                      newModulesInstalled=all(after['new_modules'].get(name) == 'installed' for name in plan()['modules']),
                      logSha256=hashlib.sha256(log.read_bytes()).hexdigest() if log.exists() else None)
        report['passed'] = bool(result.returncode == 0 and not problems and same and menus_ok and report['newModulesInstalled'])
    finally:
        cursor.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(database)))
        report['dropped'] = True
        admin.close()
        evidence_dir().mkdir(parents=True, exist_ok=True)
        write_json(evidence_dir() / 'instalacion-fundador-ensayo.json', report)
    print(json.dumps({k: v for k, v in report.items() if k not in ('moduleHashes', 'before', 'after')}, ensure_ascii=False, indent=1))
    return 0 if report['passed'] else 1


def install_arguments():
    """Un plan de solo actualización no pide instalar nada."""
    return ['-i', ','.join(plan()['modules'])] if plan()['modules'] else []


def capabilities_without_key(url):
    try:
        with urllib.request.urlopen(url + '/erpec/integrations/v1/capabilities', timeout=30) as response:
            return {'status': response.status}
    except urllib.error.HTTPError as error:
        return {'status': error.code, 'code': json.loads(error.read().decode('utf-8')).get('code')}


def verify_update(call, url):
    """Plan sin módulos nuevos: versiones cargadas iguales a las del código y clave maestra legible para los secretos."""
    modules = call('ir.module.module', 'search_read', [[('name', '=like', 'erpec\\_%'), ('state', '=', 'installed')]],
                   {'fields': ['name', 'latest_version', 'installed_version']})
    wizard = call('erpec.secret.rotation', 'create', [{}])
    inventory = call('erpec.secret.rotation', 'read', [[wizard], ['pending']])[0]
    data = {'installedModules': len(modules),
            'outdatedModules': sorted(m['name'] for m in modules if m['latest_version'] != m['installed_version']),
            'rowsPendingRotation': int(inventory['pending']),
            'deunaEnabled': call('erpec.deuna.provider', 'search_count', [[('enabled', '=', True)]]),
            'capabilitiesWithoutKey': capabilities_without_key(url)}
    passed = bool(modules) and not data['outdatedModules'] and data['capabilitiesWithoutKey']['status'] == 401
    return data, passed


def prepare_baseline():
    target = ROOT / '.cache' / (plan()['slug'] + '-baseline')
    if (target / 'addons').is_dir():
        return target / 'addons'
    target.mkdir(parents=True, exist_ok=True)
    archive = subprocess.run(['git', 'archive', plan()['baseline'], 'addons'], cwd=str(ROOT), capture_output=True, check=True)
    subprocess.run(['tar', '-x', '-C', str(target)], input=archive.stdout, check=True)
    return target / 'addons'


def healthy(supervisor, port):
    for _ in range(60):
        if supervisor.healthy(port):
            return True
        time.sleep(2)
    return False


def rpc_verify(port):
    password = json.loads((STATE / INSTANCE / 'credentials.json').read_text(encoding='utf-8'))['admin']
    url, database = 'http://127.0.0.1:%d' % port, options()['db_name']
    uid = xmlrpc.client.ServerProxy(url + '/xmlrpc/2/common').authenticate(database, 'fundador', password, {})
    if not uid:
        raise RuntimeError('No se pudo autenticar al fundador para la verificación.')
    proxy = xmlrpc.client.ServerProxy(url + '/xmlrpc/2/object')

    def call(model, method, args, kw=None):
        return proxy.execute_kw(database, uid, password, model, method, args, kw or {})

    names = plan()['modules']
    if not names:
        return verify_update(call, url)
    modules = {m['name']: m['state'] for m in call('ir.module.module', 'search_read', [[('name', 'in', names)]], {'fields': ['name', 'state']})}
    menus = call('ir.ui.menu', 'search_read', [[('name', 'in', list(plan()['menus']))]], {'fields': ['name']})
    data = {'newModules': modules, 'menus': sorted({m['name'] for m in menus}),
            'deunaConfigurations': call('erpec.deuna.provider', 'search_count', [[]]),
            'deunaEnabled': call('erpec.deuna.provider', 'search_count', [[('enabled', '=', True)]])}
    # Nada nuevo queda cobrando ni recibiendo por el solo hecho de instalarse.
    passed = (set(modules.values()) == {'installed'} and len(modules) == len(names)
              and data['menus'] == sorted(plan()['menus']) and data['deunaEnabled'] == 0)
    if PLAN == 'DEUEC26':
        data['gatewayOptions'] = call('erpec.selfservice.request', 'fields_get', [['gateway']], {'attributes': ['selection']})['gateway']['selection']
    else:
        data['checkoutApplications'] = call('erpec.checkout.app', 'search_count', [[]])
        data['capabilitiesWithoutKey'] = capabilities_without_key(url)
        passed = passed and data['checkoutApplications'] == 0 and data['capabilitiesWithoutKey']['status'] == 401
    return data, passed


def apply():
    evidence = evidence_dir() / 'instalacion-fundador-ensayo.json'
    if not evidence.is_file():
        raise RuntimeError('Falta el ensayo aislado. Ejecuta primero --rehearse.')
    rehearsal = json.loads(evidence.read_text(encoding='utf-8'))
    if not rehearsal.get('passed') or rehearsal.get('moduleHashes') != module_hashes():
        raise RuntimeError('El ensayo no está aprobado o el código cambió desde entonces. Repite --rehearse.')
    supervisor, updater = load('deuna_supervisor', 'supervisor-windows.py'), load('deuna_updater', 'update-instance.py')
    password, opts = postgres_password(), options()
    baseline = prepare_baseline()
    before = snapshot(opts['db_name'], password)
    maintenance = STATE / INSTANCE / 'maintenance.json'
    maintenance.write_text(json.dumps({'phase': PLAN, 'reason': plan()['reason']}), encoding='utf-8')
    supervisor_path = (ROOT / 'scripts/supervisor-windows.py').resolve()
    for process in psutil.process_iter(['cmdline']):
        if any(str(arg).replace('\\', '/').lower() == supervisor_path.as_posix().lower() for arg in (process.info['cmdline'] or [])):
            process.terminate()
    result = {}
    try:
        supervisor.stop(INSTANCE)
        stamp = time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())
        result = updater.update(INSTANCE, False, password, stamp, install_modules=plan()['modules'], baseline=baseline)
        if result['desfase'] != 'sin desfase':
            raise RuntimeError('Quedó desfase de esquema: ' + str(result['desfase']))
        maintenance.unlink()
        supervisor.start(INSTANCE)
        if not healthy(supervisor, supervisor.INSTANCES[INSTANCE]):
            raise RuntimeError('El fundador actualizado no responde; restaurar el respaldo ' + result.get('respaldo', '?'))
    finally:
        maintenance.unlink(missing_ok=True)
        supervisor.spawn([str(supervisor.PYTHON), str(supervisor_path)], subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    after = snapshot(opts['db_name'], password)
    unchanged = all(before[key] == after[key] for key in (*COUNT_TABLES[:3], 'account_move_total', 'account_move_id_sum'))
    verification, verified = rpc_verify(supervisor.INSTANCES[INSTANCE])
    with urllib.request.urlopen('http://127.0.0.1:%d/autoservicio' % supervisor.INSTANCES[INSTANCE], timeout=30) as response:
        autoservicio = response.status
    report = {'phase': PLAN + '-S1', 'mode': 'apply', 'instance': INSTANCE, 'respaldo': result['respaldo'], 'update': result, 'accountingUnchanged': unchanged,
              'before': {k: before[k] for k in (*COUNT_TABLES, 'account_move_total')}, 'after': {k: after[k] for k in (*COUNT_TABLES, 'account_move_total')},
              'verification': verification, 'autoservicioHttp': autoservicio,
              'passed': bool(unchanged and verified and autoservicio == 200),
              'rollback': 'scripts/restore-cm28-instance.py --report <este informe> (con --apply para ejecutar); claves y respaldos fuera de Git'}
    write_json(evidence_dir() / 'instalacion-fundador.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0 if report['passed'] else 1


def main():
    global PLAN
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', choices=sorted(PLANS), default=PLAN)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--rehearse', action='store_true')
    group.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    PLAN = args.plan
    return rehearse() if args.rehearse else apply()


if __name__ == '__main__':
    sys.exit(main())
