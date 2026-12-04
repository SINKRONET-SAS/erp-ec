# Componentes de terceros

Documento generado por `scripts/render-third-party.py`; no editar a mano. Es un inventario, **no un dictamen legal**:
las licencias son las declaradas por cada origen. El código propio (`addons/erpec_*`) no tiene licencia pública elegida;
esa decisión corresponde al titular.

## Plataforma

| Componente | Revisión | Licencia | Cómo se usa |
|---|---|---|---|
| [Odoo Community](https://github.com/odoo/odoo.git) | rama 18.0, commit `b1fd3a9eee5d575848ac649d2f5103537d8de7a4` | LGPL-3.0 | Dependencia; sus fuentes no se copian al repositorio y no se usa Enterprise |
| PostgreSQL | 17 | Licencia PostgreSQL | Servicio de base de datos; no se redistribuye |
| Imagen base y paquetes del sistema | ver `deployment/linux/Dockerfile` | las de cada paquete | No inventariadas aquí |

## Archivos de terceros incluidos

| Archivo | Origen |
|---|---|
| `addons/erpec_fiscal_native/reference/Catalogo_ATS_2026.xls` | Catálogo del anexo transaccional del SRI |
| `addons/erpec_fiscal_native/reference/Ejemplo_ATS.xml` | Ejemplo del anexo transaccional del SRI |
| `addons/erpec_fiscal_native/xsd/ComprobanteRetencion_V2.0.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/GuiaRemision_V1.1.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/LiquidacionCompra_V1.1.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/NotaCredito_V1.1.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/NotaDebito_V1.0.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/at.xsd` | Esquema del anexo transaccional del SRI |
| `addons/erpec_fiscal_native/xsd/factura_V2.1.0.xsd` | Esquema de comprobantes del SRI |
| `addons/erpec_fiscal_native/xsd/xmldsig-core-schema.xsd` | W3C / The Internet Society, licencia de software del W3C (ver su cabecera) |
| `addons/erpec_payroll/reference/Catalogo_RDEP_2024.xlsx` | Catálogo RDEP del SRI |
| `addons/erpec_payroll/xsd/Esquema_RDEP_2023.xsd` | Esquema RDEP del SRI |
| `docs/evidencias/DI25/bancario/guayaquil-articulo-formato-pago-terceros.html` | Copia de una página web de un tercero, conservada como evidencia |

Las condiciones de redistribución de estos archivos no se han revisado.

## Dependencias de Python

Versiones de `requirements-windows.txt` y `deployment/linux/requirements-linux.lock`; licencia declarada en PyPI
(consulta del 2026-12-03).

| Paquete | Versión | Plataforma | Licencia declarada |
|---|---|---|---|
| asn1crypto | 1.5.1 | ambas | MIT License |
| attrs | 26.1.0 | ambas | MIT |
| babel | 2.10.3 | ambas | BSD License |
| beautifulsoup4 | 4.15.0 | ambas | MIT License |
| cbor2 | 6.1.4 | ambas | MIT |
| certifi | 2026.10.18 | ambas | Mozilla Public License 2.0 (MPL 2.0) |
| cffi | 2.1.1 | ambas | MIT-0 |
| chardet | 5.2.0 | ambas | GNU Lesser General Public License v2 or later (LGPLv2+) |
| charset-normalizer | 3.5.1 | ambas | MIT |
| colorama | 0.4.6 | Windows | BSD License |
| cryptography | 50.0.1 | ambas | Apache-2.0 OR BSD-3-Clause |
| decorator | 5.1.1 | ambas | BSD License |
| docopt | 0.6.2 | ambas | MIT License |
| docutils | 0.20.1 | ambas | BSD License; GNU General Public License (GPL); Python Software Foundation License; Public Domain |
| et-xmlfile | 2.0.0 | ambas | MIT License |
| freezegun | 1.2.1 | ambas | Apache Software License |
| geoip2 | 2.9.0 | ambas | Apache Software License |
| gevent | 24.2.1 | Linux | MIT License |
| greenlet | 3.0.3 | Linux | MIT License |
| idna | 3.20 | ambas | BSD-3-Clause |
| isodate | 0.7.2 | ambas | BSD License |
| jinja2 | 3.1.6 | ambas | BSD License |
| libsass | 0.22.0 | ambas | MIT License |
| lxml | 6.1.3 | ambas | BSD-3-Clause |
| lxml-html-clean | 0.4.7 | ambas | BSD-3-Clause |
| markupsafe | 2.1.5 | ambas | BSD License |
| maxminddb | 3.2.0 | ambas | Apache-2.0 |
| num2words | 0.5.13 | ambas | GNU Library or Lesser General Public License (LGPL) |
| ofxparse | 0.21 | ambas | MIT License |
| openpyxl | 3.1.2 | ambas | MIT License |
| passlib | 1.7.4 | ambas | BSD |
| pillow | 13.0.0 | ambas | MIT-CMU |
| platformdirs | 4.11.8 | ambas | MIT |
| polib | 1.1.1 | ambas | MIT License |
| psutil | 5.9.8 | ambas | BSD License |
| psycopg2 | 2.9.9 | ambas | GNU Library or Lesser General Public License (LGPL) |
| pyasn1 | 0.6.5 | Linux | BSD-2-Clause |
| pyasn1-modules | 0.4.2 | Linux | BSD License |
| pycparser | 3.0 | ambas | BSD-3-Clause |
| pyopenssl | 26.4.0 | ambas | Apache Software License |
| pypdf | 6.21.4 | ambas | BSD-3-Clause |
| pypiwin32 | 223 | Windows | no declarada en PyPI |
| pypng | 0.20220715.0 | ambas | MIT License |
| pyserial | 3.5 | ambas | BSD License |
| python-dateutil | 2.8.2 | ambas | Apache Software License; BSD License |
| python-ldap | 3.4.5 | Linux | Python Software Foundation License |
| python-stdnum | 1.19 | ambas | GNU Lesser General Public License v2 or later (LGPLv2+) |
| pytz | 2026.3.post1 | ambas | MIT License |
| pyusb | 1.2.1 | ambas | BSD License |
| pywin32 | 312 | Windows | Python Software Foundation License |
| qrcode | 7.4.2 | ambas | BSD License |
| reportlab | 4.1.0 | ambas | BSD License |
| requests | 2.34.2 | ambas | Apache Software License |
| requests-file | 3.0.1 | ambas | Apache Software License |
| requests-toolbelt | 1.0.0 | ambas | Apache Software License |
| rjsmin | 1.2.0 | ambas | Apache License, Version 2.0 |
| rl-renderpm | 4.0.3 | Windows | BSD License |
| six | 1.17.0 | ambas | MIT License |
| soupsieve | 4.1.4 | ambas | MIT |
| typing-extensions | 4.16.0 | ambas | PSF-2.0 |
| urllib3 | 2.8.0 | ambas | MIT |
| vobject | 0.9.6.1 | ambas | Apache Software License |
| werkzeug | 3.1.9 | ambas | BSD-3-Clause |
| xlrd | 2.0.1 | ambas | BSD License |
| xlsxwriter | 3.1.9 | ambas | BSD License |
| xlwt | 1.3.0 | ambas | BSD License |
| zeep | 4.3.3 | ambas | MIT License |
| zope-event | 6.2 | Linux | ZPL-2.1 |
| zope-interface | 8.6 | Linux | ZPL-2.1 |
