"""Paridad de dependencias entre Windows (requirements-windows.txt) y Linux (lock de producción).

Exige versiones exactas en ambos archivos y la misma versión en los paquetes comunes; un paquete en un solo archivo
debe figurar como excepción de plataforma, y una excepción que ya no aplica también falla. Solo lee; no instala ni
consulta servicios (las vulnerabilidades las revisa pip-audit en la integración continua).

Uso:
    python scripts/check-dependency-parity.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / 'requirements-windows.txt'
LINUX = ROOT / 'deployment' / 'linux' / 'requirements-linux.lock'

WINDOWS_ONLY = {
    'colorama': 'colores de la consola de Windows',
    'pypiwin32': 'interfaz con la API de Windows',
    'pywin32': 'interfaz con la API de Windows',
    'rl-renderpm': 'motor de dibujo de ReportLab para Windows',
}
LINUX_ONLY = {
    'gevent': 'servidor de eventos de Odoo en Linux',
    'greenlet': 'dependencia de gevent',
    'pyasn1': 'dependencia de python-ldap',
    'pyasn1-modules': 'dependencia de python-ldap',
    'python-ldap': 'autenticación LDAP, requiere bibliotecas del sistema Linux',
    'zope-event': 'dependencia de gevent',
    'zope-interface': 'dependencia de gevent',
}
PIN = re.compile(r'([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+!-]+)')


def parse(text, label):
    """{nombre normalizado: versión}. Una línea que no sea `nombre==versión` es un error, no se omite."""
    pins, problems = {}, []
    for number, line in enumerate(text.splitlines(), 1):
        line = line.split('#')[0].strip()
        if not line:
            continue
        match = PIN.fullmatch(line)
        if not match:
            problems.append('%s:%d sin versión exacta: %s' % (label, number, line))
            continue
        name = re.sub(r'[-_.]+', '-', match.group(1)).lower()
        if name in pins:
            problems.append('%s:%d paquete repetido: %s' % (label, number, name))
        pins[name] = match.group(2)
    return pins, problems


def compare(windows_text, linux_text, windows_only=WINDOWS_ONLY, linux_only=LINUX_ONLY):
    """Lista de diferencias; vacía si hay paridad."""
    windows, problems = parse(windows_text, 'windows')
    linux, more = parse(linux_text, 'linux')
    problems += more
    for name in sorted(set(windows) & set(linux)):
        if windows[name] != linux[name]:
            problems.append('%s: versión distinta (windows %s, linux %s)' % (name, windows[name], linux[name]))
    for label, own, other, allowed in (('windows', windows, linux, windows_only), ('linux', linux, windows, linux_only)):
        for name in sorted(set(own) - set(other) - set(allowed)):
            problems.append('%s: solo está en %s y no es una excepción de plataforma' % (name, label))
        for name in sorted(allowed):
            if name not in own or name in other:
                problems.append('%s: la excepción de %s ya no aplica' % (name, label))
    return problems


def main():
    problems = compare(WINDOWS.read_text(encoding='utf-8'), LINUX.read_text(encoding='utf-8'))
    if problems:
        print('Dependencias sin paridad:', file=sys.stderr)
        for problem in problems:
            print('- ' + problem, file=sys.stderr)
        return 1
    print('Paridad de dependencias válida: %d paquetes en Windows, %d en Linux.'
          % (len(parse(WINDOWS.read_text(encoding='utf-8'), 'windows')[0]), len(parse(LINUX.read_text(encoding='utf-8'), 'linux')[0])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
