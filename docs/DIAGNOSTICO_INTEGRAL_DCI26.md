# Diagnóstico integral DCI26

Fecha: 2026-12-03. Rama revisada: `codex/erpec26-implementacion` en `8adf18e`. Plan de respuesta: [PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md](PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md).

## Método y alcance

| Revisión | Cómo | Resultado |
|---|---|---|
| Regresiones | Suite integrada (`scripts/test-integrated.py`) sobre una base temporal con todos los módulos propios, antes de modificar código | Ver «Línea base» |
| Gobierno y coherencia | `verify-governance`, `verify-project-state`, `test-governance`, `test-project-state`, `check-module-versions`, `render-di25-matrix --check`, cálculos DI06 y ejecutor de demo DI25 | Sin fallos |
| Texto | Barrido de los archivos versionados: UTF-8, BOM, secuencias de mojibake, acentos perdidos, caracteres de control y marcas de conflicto | Sin mojibake propio (H9) |
| Secretos | Patrones de claves, tokens, certificados y contraseñas en el árbol y en el historial | Solo credenciales sintéticas de pruebas |
| Esquema de las instancias | `scripts/check-schema-drift.py` (solo lectura) | Sin desfase en `fundador`, `demo`, `a`, `b` ni en el respaldo del fundador; una columna ausente en la configuración de un respaldo de la demo que no está en servicio |
| Código | Lectura dirigida de pagos (PayPhone, DEUNA, autoservicio), conector fiscal, emisión nativa y derechos | H1 a H6 y H8 |
| Fuentes de integración | `sinkroniq-mobile` y `nuevo_nomina`, **solo lectura** | Contrato vigente descrito abajo |

No se revisó línea por línea la totalidad de los 29 módulos ni se probó contra servicios externos reales (DEUNA, PayPhone, SRI).

## Hallazgos

### H1 · El webhook DEUNA puede perder la notificación (error, alta)

`addons/erpec_deuna/controllers/main.py` lee `request.httprequest.get_data(cache=False)`. Odoo reintenta la petición completa ante un fallo de serialización de PostgreSQL, y la cola de DEUNA bloquea las mismas filas, así que el choque es plausible. En el segundo intento el flujo ya está consumido, el cuerpo llega vacío y la respuesta es 400: DEUNA lo interpreta como notificación inválida. La consulta periódica de 24 horas mitiga, no corrige.

### H2 · Renovación pendiente devuelta en otro canal (error, media)

`erpec.selfservice.request._create_signup` comprueba solo `pending.payment_id.state` (PayPhone). Con una renovación pendiente de otro canal, la devuelve aunque la persona haya elegido PayPhone, y viceversa: es una sustitución silenciosa que el plan DEUEC26 prohíbe.

### H3 · Un trabajo defectuoso detiene la cola del conector fiscal (robustez, media)

`erpec.fiscal.job._cron_process` llama `action_process` en bucle sin savepoint. Un error que no sea del protocolo (por ejemplo, una clave cifrada ilegible) aborta el lote y los demás trabajos no avanzan. La emisión nativa ya aísla cada trabajo.

### H4 · DEUNA no cobra facturas del ERP (brecha, alta)

`erpec.deuna.payment` exige un contrato del servicio. Una organización no puede cobrar por DEUNA una factura emitida a su cliente ni registrar esa cobranza.

### H5 · Retorno sin salida (experiencia, baja)

La página de retorno de DEUNA informa el estado pero no ofrece volver al origen; la revisión móvil pide retorno automático **y** enlace manual.

### H6 · Sin entrada para checkouts externos (brecha, alta)

SKNOMINA y el Facturador ya describen un contrato de facturación (`/api/integrations/.../invoices`, versión `1.0`). El ERP solo lo consume como cliente hacia el Facturador; no lo ofrece. No hay forma de registrar venta, factura y cobranza de un pago cerrado en otra aplicación.

### H7 · Repositorio público declarado privado (gobierno y seguridad, alta)

`SINKRONET-SAS/erp-ec` tiene visibilidad **pública** (consulta autenticada y anónima a la API de GitHub el 03-12-2026), mientras `README.md` lo declaraba privado y los manifiestos son `Other proprietary`. No se hallaron secretos reales en el árbol ni en el historial, pero el código propietario es visible. La visibilidad es una decisión del titular y no se modificó; se corrige la afirmación documental.

### H8 · Alcance de la emisión nativa (límite)

El motor propio emite a compradores con RUC o cédula, con dirección, IVA 0 %, 15 %, exento o no objeto, formas de pago `01` y `15` a `21`, y régimen general. Pasaporte, exterior, consumidor final, ICE y regímenes especiales requieren ampliar el contrato fiscal.

### H9 · Integridad de texto

Sin mojibake propio. Las coincidencias del barrido son legítimas: un literal de un XSD del SRI, el BOM de `at.xsd` que se conserva tal como lo publica la fuente, URL con parámetros, citas de un diagnóstico anterior, una expresión regular y evidencias históricas.

### H11 · Las facturas con descripciones de varias líneas no se emiten (error, alta)

Hallado al ejecutar DCI26-04, no por la revisión inicial. Odoo arma la línea facturada desde una orden de venta como «nombre del producto, salto de línea, descripción»; el esquema del SRI no admite saltos de línea ni más de 300 caracteres en `descripcion`, así que la emisión nativa respondía «XML incompatible con el esquema SRI». Las pruebas existentes usaban líneas escritas a mano de una sola línea. Corrección: el comprobante recibe la descripción en una línea y recortada a 300 caracteres; el asiento conserva el texto completo.

### H12 · Un cobro defectuoso detiene las colas de pago (robustez, alta)

Hallado en la revisión final (DCI26-06). Las colas de DEUNA y PayPhone solo capturaban errores de validación y de acceso. Un `UserError` de Odoo (por ejemplo, un periodo contable cerrado al registrar la cobranza de una factura) o un error inesperado abortaba la tarea, y como el lote va por antigüedad, los cobros posteriores quedaban sin procesar en cada ejecución. Corrección: el error queda en el cobro afectado y la cola continúa; los conflictos de concurrencia de PostgreSQL se siguen propagando para reintentar.

### H13 · Fecha en UTC de los orígenes (error, media)

Hallado en la revisión final (DCI26-06) al releer el cliente de SKNOMINA: `invoice.issueDate` se calcula en UTC, así que entre las 19:00 y las 24:00 de Ecuador es el día siguiente. La regla «la fecha no puede ser futura» lo habría detenido cada noche. Corrección: una fecha igual al día UTC en curso y posterior al día de Ecuador se registra con el día de Ecuador.

### H14 · Sello con finales de línea distintos a los de Git (gobierno, media)

Hallado en la revisión final (DCI26-06). `addons/erpec_fiscal_connector/tests/test_connector.py` quedó con CRLF en disco tras la edición de DCI26-01; Git guarda LF, pero el sello calculó la huella sobre el disco. La verificación local pasaba y `verify-governance --git`, que corre en la integración continua, fallaba. Corrección: archivo normalizado a LF y `scripts/seal-auditlock.cjs` rechaza sellar un texto con CRLF.

### H10 · Pendientes externos y de operación

DEUNA: Sandbox respondió 401 en `payment/info`, el webhook no está registrado y la producción no está confirmada. Las instancias vivas ejecutan el código del árbol de trabajo, pero un módulo nuevo solo existe donde se instale, con autorización y respaldo.

## Fuentes de integración revisadas (solo lectura)

`sinkroniq-mobile` (con cambios sin confirmar de otra sesión; no se tocó):

- `docs/canales-pago-deuna-2026/`: propuesta de gobierno para el ERP, diagnóstico de venta de firmas con retorno y contabilidad, y su segunda pasada. Piden: autoridad contable del ERP como candidata, bandejas durables, idempotencia, empresa explícita, cuenta de tránsito por pasarela, no confundir pago con depósito y no sustituir pasarelas en silencio.
- `backend/src/routes/integrations/v1.js` y servicios: `GET /capabilities`, `POST /invoices`, `GET /invoices/:externalReference`; `descuento` es un importe **por unidad**.

`nuevo_nomina`:

- `backend/src/services/facturadorClient.js`: base, clave y ruta configurables (`SINKRONET_FACTURADOR_BASE_URL`, `_API_KEY`, `_INVOICE_PATH`).
- `fiscalInvoiceService.js`: envía `externalReference`, `customer`, `invoice` (ítems, `payments` con forma `20`, `metadata` con transacción, proveedor y producto) solo para transacciones aprobadas; encabezado `Idempotency-Key`; un estado desconocido se trata como «solicitada».

Consecuencia: una entrada del ERP con la **misma forma** permite que un origen cambie de destino por configuración, sin que este plan modifique esos repositorios.

## Línea base

Ejecutada el 03-12-2026 sobre `8adf18e`, antes de modificar código, en base, rol y filestore temporales: **831 pruebas, 0 fallos, 0 errores y 3 omisiones** (las tres de tesorería exigen la demo sembrada y se ejecutan sobre una copia de ella por otra vía). Los mensajes `ERROR` de PostgreSQL por clave duplicada del registro corresponden a pruebas que verifican restricciones de unicidad. Resumen: [evidencias/DCI26/linea-base.json](evidencias/DCI26/linea-base.json).

Conclusión: no se detectaron regresiones en lo cubierto por pruebas; H1, H2 y H3 no estaban cubiertos.

## Verificación final

Ejecutada el 03-12-2026 al cerrar DCI26-06:

- Suite integrada: **894 pruebas, 0 fallos, 0 errores y 3 omisiones** (las mismas tres de la línea base), en base temporal.
- Texto: sin BOM ni mojibake propio; las coincidencias del barrido son las legítimas de H9.
- Secretos: en el árbol solo valores sintéticos de pruebas; sin coincidencias de claves o tokens en el historial.
- Esquema: sin desfase en `fundador`, `demo`, `a`, `b` ni en el respaldo del fundador; se mantiene la columna ausente en el respaldo de la demo fuera de servicio. La configuración `shared` sirve varias bases sin `db_name` fijo y el script no puede revisarla.
- Repositorios fuente: `sinkroniq-mobile` y `nuevo_nomina` solo se leyeron.
- Posterior (DCI26-S1): con autorización, `.venv` pasó a `lxml_html_clean` 0.4.7 y `fundador` recibió los dos módulos nuevos ([evidencia](evidencias/DCI26/instalacion-fundador.json)).
