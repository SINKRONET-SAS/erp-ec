# Plan Haiky DEUEC26 — Canales de pago DEUNA Negocios en el ERP EC

Fecha: 2026-12-01.
Estado: `en ejecución` (el cierre de cada fase se registra en `.vscode/AuditLock.json`, bloque `paymentChannelsDeunaDEUEC26`).
Código: `DEUEC26`. Prompts: `.github/prompts/ERPEC26-DEUEC26-00.md` a `-06.md`. Complementa al plan ERPEC26; no cierra ni reabre ninguna de sus fases.

## Origen y autorización

El titular pidió revisar `C:\proyectos web\sinkroniq-mobile\docs\canales-pago-deuna-2026` y el resto de ese repositorio para generar un plan de implementación de los canales de pago DEUNA **para el ERP EC**, con su gobierno (contexto, AuditLock, prompts por fases según RULES.md), ejecutar todos sus prompts, verificar que no haya errores, regresiones ni mojibake, corregir lo que falle, y publicar con commit y push. Esta solicitud autoriza implementar, probar localmente y publicar. No autoriza llamadas con credenciales reales, producción, cobros ni cambios en repositorios fuente.

## Fuentes revisadas (solo lectura)

Repositorio `sinkroniq-mobile` (no se modificó; tenía cambios locales sin confirmar de otra sesión):

- `docs/canales-pago-deuna-2026/PLAN_HAIKY_DEU26_CANALES_PAGO_DEUNA_2026.md` y `DEU26_R5_REVISION_TECNICA_Y_EJECUCION_20261130.md`: contrato **DEUNA Negocios** (PDF técnico de DEUNA), decisiones, bloqueos y resultados.
- `backend/src/services/deunaNegociosGatewayService.js` y `deunaNegociosWebhookService.js`: adaptador ya probado con respuestas simuladas, usado como referencia de campos, estados y validaciones.
- `AUDITORIA_DEU26_R3_ALCANCE_COMERCIAL_Y_CLIENTES.md`, `DEU26_07_EJECUCION_BLOQUEADA_20261124.md`: alcance comercial y compuertas externas.

Limitación: en esta ejecución no se volvió a abrir el PDF de DEUNA; los nombres de campos y estados se toman del adaptador móvil y de su revisión R5. Si el PDF o el TPM de DEUNA difieren, prevalecen ellos y se corrige aquí antes de habilitar el canal.

## Contrato DEUNA Negocios que se implementa

| Operación | Contrato (Sandbox) | Uso en el ERP |
|---|---|---|
| Solicitar cobro | `POST https://apis-merchant.qa.deunalab.com/merchant/v1/payment/request` con `x-api-key` y `x-api-secret` | Un cobro por contrato. Cuerpo: `pointOfSale`, `qrType=dynamic`, `amount` (USD, 2 decimales), `detail` (1 a 50 caracteres), `internalTransactionReference` (menos de 20 caracteres), `format=0` (enlace), `callbackUrl` opcional y `expiredTime` opcional. Respuesta esperada: `status "1"`, `deeplink`, `transactionId` |
| Consultar cobro | `POST .../merchant/v1/payment/info` con `idTransacionReference` (nombre literal del contrato) e `idType` `1` (referencia interna) | Única fuente de verdad del pago. Exige `SUCCESS`, referencia, monto, `USD` y punto de venta coincidentes |
| Notificación | Webhook HTTPS configurado en el Portal de Negocios, con encabezado propio opcional | Solo **dispara** la consulta de servidor; su contenido no acredita nada y no se registra |
| Devolución | `.../payment/refund` | **No se implementa**: contrato y reglas de devolución sin confirmar |

Formatos QR y código de 6 dígitos (`format` 1 a 5) no se implementan: la forma de su respuesta y la vigencia del código numérico no están confirmadas (el PDF se contradice). Solo enlace.

## Decisiones de arquitectura

1. **Módulo propio `erpec_deuna`**, separado de `erpec_payphone`. Mismo patrón (configuración privada por organización, pago por contrato, cola durable, retorno público sin autoridad), pero sin compartir modelos, credenciales ni estados con PayPhone.
2. **Una autoridad de cobro por contrato** (RULES §11): el contrato lleva `billing_owner = deuna_test` o `payphone_test`; nunca ambos. `action_activate` exige un pago DEUNA confirmado y conciliado para `deuna_test`.
3. **DRY en la conciliación**: la activación del contrato y la solicitud de instancia que hoy vive en `erpec.payphone.payment._reconcile` se extrae a `erpec.subscription._settle_confirmed_payment()` (módulo `erpec_provision`) y la usan ambos canales. Sin cambio de comportamiento para PayPhone (sus pruebas deben seguir en verde).
4. **Host fijo, sin SSRF**: la base de la API es una constante (`apis-merchant.qa.deunalab.com`, solo HTTPS). No hay campo configurable de URL de API. No existe ruta a producción: el host de producción de DEUNA Negocios no está confirmado por escrito, así que el canal **solo opera en Sandbox** hasta una fase futura autorizada.
5. **Secretos cifrados** con `erpec_secrets` (clave API, secreto API y secreto del webhook), nunca en claro, en Git, en logs ni en capturas. El punto de venta es un identificador sensible: solo administradores lo ven; no se guarda en el repositorio.
6. **Webhook no es fuente de verdad**: ruta `POST /payment/deuna/webhook`, credencial propia en encabezado comparada en tiempo constante, cuerpo acotado, respuesta uniforme. Solo `SUCCESS` dispara la consulta a `payment/info`; el cuerpo (que contiene datos personales) no se registra ni se almacena. Estados no finales → 200 sin activar. Fallo de la consulta → 5xx para que DEUNA reintente.
7. **Idempotencia**: una referencia interna de 18 caracteres (`SK` + 16 hexadecimales), única; un pago ya aprobado no vuelve a consultar ni a conciliar; el POST de cobro nunca se reintenta si el resultado es ambiguo (queda en revisión, igual que PayPhone).
8. **Regla de elección del cliente (compatibilidad PayPhone)**: PayPhone sigue siendo el canal vigente y el valor inicial. La elección expresa del cliente prevalece y llega intacta al servidor. Si el canal elegido no está disponible, el autoservicio informa el bloqueo y se detiene; **nunca sustituye en silencio** un canal por otro. Solo se muestran las opciones que el catálogo del servidor marca como disponibles.
9. **Exposición frontend (RULES §8)**: configuración y pagos DEUNA en el menú ERP EC (solo administración) con estados y bloqueos legibles con su siguiente acción; selector de canal y progreso en el autoservicio; estado visible "bloqueado por validación externa" mientras falte Sandbox.
10. **Canal apagado por defecto**: sin configuración completa y confirmada, DEUNA no aparece como opción ni genera cobros.

## Fases y compuertas

Cada fase requiere el AuditLock anterior firmado y deja evidencia verificable. Commits `phase: DEUEC26-0X task: <Y.Z>` (RULES §9). El cierre de una fase solo registra validaciones realmente ejecutadas.

| Fase | Entrega | Compuerta |
|---|---|---|
| DEUEC26-00 | Gobierno: este plan, prompts 00 a 06, contexto, plan maestro y AuditLock | `node scripts/verify-governance.cjs` válido |
| DEUEC26-01 | Auditoría de acoplamiento a PayPhone en el ERP y extracción de `_settle_confirmed_payment` | Pruebas de PayPhone, suite y autoservicio sin regresión |
| DEUEC26-02 | `erpec_deuna`: configuración privada cifrada, estado/bloqueos y cliente HTTP con validaciones | Pruebas del cliente con respuestas simuladas, sin red |
| DEUEC26-03 | Pago DEUNA: estados, cola, confirmación `payment/info`, conciliación idempotente, `billing_owner` | Pruebas de monto/referencia/moneda/POS, duplicados y activación |
| DEUEC26-04 | Webhook y retorno públicos | Pruebas HTTP: credencial inválida, referencia inválida, no `SUCCESS`, reintento, sin registro de datos personales |
| DEUEC26-05 | Frontend: vistas, menús, bloqueos y selector de canal del autoservicio | Prueba de vistas, de catálogo y de no sustitución silenciosa |
| DEUEC26-06 | Verificación integral, mojibake, gobierno, documentación operativa y cierre | Suite completa de los módulos afectados, `verify-governance`, UTF-8, `git diff --check` |

## Variables y campos de configuración

Se cargan en Odoo (Configurar DEUNA), nunca en Git. Los tres secretos y el punto de venta no se reproducen en documentos.

| Campo | Uso | Obligatorio para habilitar |
|---|---|---|
| Clave API / Secreto API | `x-api-key` / `x-api-secret` de Sandbox (cifrados) | Sí |
| Punto de venta | `pointOfSale` entregado por DEUNA para este producto | Sí |
| Secreto del webhook y nombre del encabezado | Credencial propia que DEUNA enviará; no es la clave API | Sí |
| Dominio público HTTPS | Base de la URL del webhook y del retorno (sin IP, URL completa de 200 caracteres como máximo) | Sí |
| Confirmaciones | Sandbox confirmado y webhook registrado en el Portal de Negocios | Sí |
| Expiración (minutos) | Opcional, 1 a 720 para QR dinámico; 0 = no se envía | No |

## Pendientes externos (bloqueos que no resuelve este plan)

1. Sandbox respondió HTTP 401 a `payment/info` en la revisión móvil R5: validar credenciales y punto de venta con DEUNA.
2. Registrar la URL HTTPS del webhook y su encabezado en el Portal de Negocios; hasta entonces no hay notificaciones.
3. Aclarar con DEUNA: estado final devuelto por `payment/info` (se asume `SUCCESS`), campos exactos de la respuesta, formato del código numérico, host de producción, tarjetas ecommerce, comisiones y fecha de abono.
4. Prueba real de un pago de Sandbox con conciliación completa.
5. Autorización específica para producción. Hasta entonces el canal está limitado a Sandbox por código.

Estos puntos se muestran en la pantalla de configuración como bloqueo con su siguiente acción. No se declara homologación, activación ni cumplimiento comercial.

## Fuera de alcance

Producción, devoluciones, QR y código numérico, tarjetas ecommerce, recurrencia, tokenización, conciliación bancaria de payout, cualquier llamada con credenciales reales y cualquier cambio en `sinkroniq-mobile`.

## Rollback

Sin migraciones de datos existentes: `erpec_deuna` es un módulo nuevo. Desinstalarlo se bloquea si hay pagos DEUNA (evidencia). Para retirar el canal: desactivar el canal, resolver pagos abiertos, conservar base y registros y revertir el commit del cierre. La extracción de `_settle_confirmed_payment` es retrocompatible; revertir el commit restaura el código previo. No borrar contratos, pagos ni bases para revertir código.

## Resultado de ejecución

Ejecutado el 01-12-2026 en base vacía aislada y con respuestas simuladas; evidencias en `docs/evidencias/DEUEC26/`. Guía operativa: [DEUNA_LOCAL.md](DEUNA_LOCAL.md).

| Fase | Estado | Evidencia |
|---|---|---|
| DEUEC26-00 | completed-pass | Gobierno válido |
| DEUEC26-01 | completed-pass | 60 pruebas de suite, aprovisionamiento, PayPhone y autoservicio sin fallos tras la extracción |
| DEUEC26-02 | completed-pass | Configuración cifrada y cliente HTTP simulado: 30 pruebas |
| DEUEC26-03 | completed-pass | Pago, confirmación y conciliación: 56 pruebas del módulo |
| DEUEC26-04 | completed-pass | Webhook y retorno: 75 pruebas del módulo |
| DEUEC26-05 | completed-pass | Frontend y selector de canal; seis módulos: 187 pruebas |
| DEUEC26-06 | completed-pass (implementación local) | Ocho módulos, 216 pruebas, 0 fallos; PayPhone 32/32 sin cambios |

**Pruebas por módulo (DEUEC26-06):** `erpec_deuna` 75, `erpec_selfservice_deuna` 18, `erpec_selfservice` 43 (29 previas más 14 nuevas), `erpec_payphone` 32, `erpec_provision` 4, `erpec_suite` 15, `erpec_website_entry` 17, `erpec_acceptance` 12.

**Hallazgos propios corregidos durante la ejecución:** el secreto en claro permanecía en la caché del entorno tras guardarse (se invalida al cifrar); mis pruebas HTTP iniciales alcanzaban otro servidor local por un puerto compartido y se fijó un puerto libre propio; una expectativa errónea de una prueba (los campos monetarios ya redondean a dos decimales).

**No ejecutado, con motivo:** ninguna llamada real a DEUNA Sandbox (bloqueado: credenciales, punto de venta y webhook sin validar con DEUNA); `check-schema-drift` sobre instancias existentes (los módulos nuevos no están instalados en ellas); la suite integrada completa se deja a la CI del SHA publicado.

**Estado del canal:** implementado y probado localmente, **apagado por defecto y limitado a Sandbox**. No se declara homologación, cobro real, tarjetas ecommerce, comisiones, abono ni producción. Los pendientes externos de la sección anterior siguen abiertos.
