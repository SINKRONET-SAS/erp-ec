"""Genera THIRD_PARTY.md desde las fuentes del repositorio: revisión de Odoo, dependencias fijadas, licencias declaradas
registradas en docs/referencias/licencias-dependencias.json y archivos de terceros incluidos. Es un inventario, no un
dictamen legal, y no elige la licencia del código propio.

Uso:
    python scripts/render-third-party.py           # escribe el documento
    python scripts/render-third-party.py --check   # falla si está desactualizado o falta un registro
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'THIRD_PARTY.md'
LICENSES = ROOT / 'docs' / 'referencias' / 'licencias-dependencias.json'
SPEC = importlib.util.spec_from_file_location('dependency_parity', ROOT / 'scripts' / 'check-dependency-parity.py')
parity = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(parity)

# Archivos de terceros conservados en el repositorio. Todo esquema o catálogo bajo addons/*/xsd o reference debe constar.
BUNDLED = {
    'addons/erpec_fiscal_native/xsd/ComprobanteRetencion_V2.0.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/GuiaRemision_V1.1.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/LiquidacionCompra_V1.1.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/NotaCredito_V1.1.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/NotaDebito_V1.0.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/factura_V2.1.0.xsd': 'Esquema de comprobantes del SRI',
    'addons/erpec_fiscal_native/xsd/at.xsd': 'Esquema del anexo transaccional del SRI',
    'addons/erpec_fiscal_native/xsd/xmldsig-core-schema.xsd': 'W3C / The Internet Society, licencia de software del W3C (ver su cabecera)',
    'addons/erpec_fiscal_native/reference/Catalogo_ATS_2026.xls': 'Catálogo del anexo transaccional del SRI',
    'addons/erpec_fiscal_native/reference/Ejemplo_ATS.xml': 'Ejemplo del anexo transaccional del SRI',
    'addons/erpec_payroll/reference/Catalogo_RDEP_2024.xlsx': 'Catálogo RDEP del SRI',
    'addons/erpec_payroll/xsd/Esquema_RDEP_2023.xsd': 'Esquema RDEP del SRI',
    'docs/evidencias/DI25/bancario/guayaquil-articulo-formato-pago-terceros.html': 'Copia de una página web de un tercero, conservada como evidencia',
}


def unlisted():
    found = [path for pattern in ('addons/*/xsd/*', 'addons/*/reference/*') for path in ROOT.glob(pattern) if path.is_file()]
    return sorted(path.relative_to(ROOT).as_posix() for path in found if path.relative_to(ROOT).as_posix() not in BUNDLED)


def render():
    upstream = json.loads((ROOT / 'upstream.json').read_text(encoding='utf-8'))
    record = json.loads(LICENSES.read_text(encoding='utf-8'))
    windows = parity.parse(parity.WINDOWS.read_text(encoding='utf-8'), 'windows')[0]
    linux = parity.parse(parity.LINUX.read_text(encoding='utf-8'), 'linux')[0]
    problems = ['sin esquema registrado: ' + path for path in unlisted()]
    problems += ['archivo declarado inexistente: ' + path for path in BUNDLED if not (ROOT / path).is_file()]
    rows = []
    for name in sorted(set(windows) | set(linux)):
        version = windows.get(name) or linux[name]
        entry = record['packages'].get(name)
        if not entry or entry['version'] != version:
            problems.append('sin licencia registrada para %s %s' % (name, version))
            continue
        platform = 'ambas' if name in windows and name in linux else 'Windows' if name in windows else 'Linux'
        rows.append('| %s | %s | %s | %s |' % (name, version, platform, entry['license'] or 'no declarada en PyPI'))
    if problems:
        raise ValueError('; '.join(problems))
    lines = [
        '# Componentes de terceros',
        '',
        'Documento generado por `scripts/render-third-party.py`; no editar a mano. Es un inventario, **no un dictamen legal**:',
        'las licencias son las declaradas por cada origen. El código propio (`addons/erpec_*`) no tiene licencia pública elegida;',
        'esa decisión corresponde al titular.',
        '',
        '## Plataforma',
        '',
        '| Componente | Revisión | Licencia | Cómo se usa |',
        '|---|---|---|---|',
        '| [Odoo Community](%s) | rama %s, commit `%s` | %s | Dependencia; sus fuentes no se copian al repositorio y no se usa Enterprise |'
        % (upstream['repository'], upstream['branch'], upstream['commit'], upstream['license']),
        '| PostgreSQL | %s | Licencia PostgreSQL | Servicio de base de datos; no se redistribuye |' % upstream['postgresql'],
        '| Imagen base y paquetes del sistema | ver `deployment/linux/Dockerfile` | las de cada paquete | No inventariadas aquí |',
        '',
        '## Archivos de terceros incluidos',
        '',
        '| Archivo | Origen |',
        '|---|---|',
    ]
    lines += ['| `%s` | %s |' % (path, BUNDLED[path]) for path in sorted(BUNDLED)]
    lines += ['', 'Las condiciones de redistribución de estos archivos no se han revisado.', '',
              '## Dependencias de Python', '',
              'Versiones de `requirements-windows.txt` y `deployment/linux/requirements-linux.lock`; licencia declarada en PyPI',
              '(consulta del %s).' % record['queried'], '',
              '| Paquete | Versión | Plataforma | Licencia declarada |', '|---|---|---|---|']
    return chr(10).join(lines + rows) + chr(10)


def main():
    try:
        text = render()
    except ValueError as error:
        print('No se pudo generar el inventario de terceros: %s' % error, file=sys.stderr)
        return 1
    if '--check' in sys.argv:
        if not OUTPUT.is_file() or OUTPUT.read_text(encoding='utf-8') != text:
            print('THIRD_PARTY.md está desactualizado; ejecuta python scripts/render-third-party.py', file=sys.stderr)
            return 1
        print('Inventario de terceros vigente.')
        return 0
    OUTPUT.write_bytes(text.encode('utf-8'))
    print('THIRD_PARTY.md generado.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
