"""Pruebas de los canales de pago en una base vacía y aislada (DEUEC26).

No toca el piloto ni copia datos: crea una base nueva desde template0, instala los módulos indicados, ejecuta las
pruebas con respuestas simuladas (sin llamadas a DEUNA ni PayPhone) y elimina la base al terminar. Conserva el
registro y un reporte con huellas de los archivos probados en .cache/windows/deuna-test-result.json.

Uso:
    .venv/Scripts/python.exe scripts/verify-deuna.py [--modules a,b] [--tags /a,/b] [--keep-db]
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import socket
from pathlib import Path
import subprocess
import sys
import uuid

import psycopg2
from psycopg2 import sql

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.cache/windows'
PYTHON = ROOT / '.venv/Scripts/python.exe'
ODOO = ROOT / '.cache/odoo-community/odoo-bin'
DEFAULT_MODULES = ('erpec_suite', 'erpec_provision', 'erpec_payphone', 'erpec_selfservice', 'erpec_deuna', 'erpec_selfservice_deuna')


def free_port():
    """Puerto libre propio: las pruebas HTTP no deben alcanzar el piloto ni otro servidor local."""
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def module_hashes(modules):
    return {
        path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for module in modules
        for path in (ROOT / 'addons' / module).rglob('*')
        if path.is_file() and path.suffix in ('.py', '.xml', '.csv') and '__pycache__' not in path.parts
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--modules', default=','.join(m for m in DEFAULT_MODULES if (ROOT / 'addons' / m).is_dir()))
    parser.add_argument('--tags', default='')
    parser.add_argument('--keep-db', action='store_true')
    args = parser.parse_args()
    modules = tuple(m for m in args.modules.split(',') if m)
    tags = args.tags or ','.join('/' + m for m in modules)

    private = json.loads((STATE / 'credentials.json').read_text(encoding='utf-8'))
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    db = 'erpec_deuna_test_' + uuid.uuid4().hex[:10]
    connection = psycopg2.connect(host='127.0.0.1', port=55487, user='postgres', password=private['postgres'], dbname='postgres')
    connection.autocommit = True
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL('CREATE DATABASE {} OWNER erpec_a TEMPLATE template0').format(sql.Identifier(db)))
        cursor.execute(sql.SQL('REVOKE ALL ON DATABASE {} FROM PUBLIC').format(sql.Identifier(db)))
    log = STATE / ('deuna-test-' + stamp + '.log')
    data_dir = STATE / ('deuna-test-data-' + stamp)
    before = module_hashes(modules)
    command = [str(PYTHON), str(ODOO), '-c', str(STATE / 'a/odoo.conf'), '-d', db, '--db-filter', '^' + db + '$',
               '--data-dir', str(data_dir), '-i', ','.join(modules), '--test-enable', '--test-tags', tags,
               '--stop-after-init', '--no-http', '--max-cron-threads', '0', '--http-interface', '127.0.0.1', '--http-port', str(free_port()), '--logfile', str(log)]
    result = subprocess.run(command, env={**os.environ, 'PYTHONUTF8': '1'})
    unchanged = before == module_hashes(modules)
    text = log.read_text(encoding='utf-8', errors='replace') if log.exists() else ''
    # Fallo real: marcador de prueba fallida o resumen con fallos/errores. Un ERROR de registro esperado por un caso no cuenta.
    failures = [line for line in text.splitlines() if re.search(r'(FAIL|ERROR): \w+\.test_', line)]
    summary = re.findall(r'(\d+) failed, (\d+) error\(s\) of (\d+) tests', text)
    failed_total = sum(int(a) + int(b) for a, b, _ in summary[-1:])
    tests_total = int(summary[-1][2]) if summary else None
    if not args.keep_db:
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL('DROP DATABASE IF EXISTS {} WITH (FORCE)').format(sql.Identifier(db)))
    connection.close()
    report = {'database': db, 'databaseDropped': not args.keep_db, 'modules': list(modules), 'tags': tags,
              'log': str(log), 'exitCode': result.returncode, 'filesUnchangedDuringRun': unchanged,
              'failedTests': failures[:20], 'failedTotal': failed_total, 'testsReported': tests_total, 'testsPerModule': re.findall(r'odoo\.tests\.stats: (\w+): (\d+) tests', text),
              'scope': 'Base vacía aislada; respuestas simuladas; sin llamadas a DEUNA ni PayPhone; sin datos del piloto',
              'sourceDataCopied': False,
              'logSha256': hashlib.sha256(log.read_bytes()).hexdigest() if log.exists() else None,
              'moduleHashes': before}
    (STATE / 'deuna-test-result.json').write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({k: v for k, v in report.items() if k != 'moduleHashes'}, ensure_ascii=False))
    if not unchanged:
        print('Los archivos cambiaron durante las pruebas; repite el ensayo.', file=sys.stderr)
        return 1
    return result.returncode or (1 if failures or failed_total or not tests_total else 0)


if __name__ == '__main__':
    sys.exit(main())
