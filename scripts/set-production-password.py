"""Define la contraseña del administrador de la instancia de producción. Se escribe sin mostrarse ni guardarse.

Uso (desde la raíz del repositorio, en una terminal propia):
    python scripts/set-production-password.py
"""
import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / '.cache' / 'windows' / 'produccion'
MINIMUM = 12


def main():
    if not (DIRECTORY / 'initialized.json').exists():
        print('La instancia de producción no está creada.')
        return 1
    password = getpass.getpass('Nueva contraseña del usuario admin (mínimo %d caracteres): ' % MINIMUM)
    if len(password) < MINIMUM:
        print('La contraseña es demasiado corta; no se cambió nada.')
        return 1
    if password != getpass.getpass('Repítela: '):
        print('Las contraseñas no coinciden; no se cambió nada.')
        return 1
    # El valor viaja por la entrada estándar: no aparece en la línea de órdenes ni en archivos.
    code = "env.ref('base.user_admin').with_context(no_reset_password=True).write({'password': %r})\nenv.cr.commit()\nprint('CLAVE_ACTUALIZADA')\n" % password
    result = subprocess.run(
        [str(ROOT / '.venv/Scripts/python.exe'), str(ROOT / '.cache/odoo-community/odoo-bin'), 'shell', '-c',
         str(DIRECTORY / 'odoo.conf'), '--no-http'], cwd=ROOT, input=code, capture_output=True, text=True,
        encoding='utf-8', errors='replace', env={**os.environ, 'PYTHONUTF8': '1'}, timeout=600)
    if result.returncode or 'CLAVE_ACTUALIZADA' not in result.stdout:
        print('No se pudo cambiar la contraseña; revisar %s' % (DIRECTORY / 'odoo.log'))
        return 1
    print('Contraseña actualizada. Usuario: admin. URL local: http://127.0.0.1:8269')
    return 0


if __name__ == '__main__':
    sys.exit(main())
