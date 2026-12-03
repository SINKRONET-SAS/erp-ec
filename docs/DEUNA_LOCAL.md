# DEUNA Negocios en el ERP EC: DEUEC26

Plan: [PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md](PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md). Este documento describe el estado real del código y cómo operarlo. Se completa a medida que cierran las fases; no sustituye la validación de DEUNA.

## Auditoría de acoplamiento a PayPhone (DEUEC26-01)

Verificada con `grep` el 01-12-2026 sobre `addons/`:

| Punto | Acoplamiento | Decisión |
|---|---|---|
| `erpec_payphone` · `Subscription.billing_owner` | Añade `payphone_test`; `action_activate` exige pago PayPhone aprobado y conciliado | Patrón replicable: `erpec_deuna` añade `deuna_test` con su propia regla. Un contrato tiene un solo cobrador |
| `erpec_payphone` · `Payment._reconcile` | Mezclaba verificación del cobro (pasarela) con fijación de fechas, autorización del contrato y solicitud de instancia (contrato) | **Extraído** a `erpec.subscription._settle_confirmed_payment()` en `erpec_provision`; PayPhone y DEUNA la comparten sin cambio de comportamiento |
| `erpec_selfservice` · `_create_signup` | Exige proveedor PayPhone y fija `billing_owner='payphone_test'` y un `erpec.payphone.payment` | Se introduce el campo `gateway` (PayPhone por defecto), un catálogo de canales y un punto de extensión por canal (DEUEC26-05) |
| `erpec_selfservice` · `payment_id`, `_compute_state` | Estado de la solicitud derivado solo del pago PayPhone | El puente `erpec_selfservice_deuna` añade el pago DEUNA y amplía el estado sin que el autoservicio dependa de `erpec_deuna` |
| Plantillas del autoservicio | Texto fijo «Pago por PayPhone», botón «Solicitar pago por PayPhone», enlace `/payment/payphone/checkout/` | Selector de canal, etiquetas por canal y enlace según el pago de la solicitud |
| `erpec_suite` · catálogo y plan | Mensajes «catálogo de PayPhone» y «cobra por PayPhone» | Solo texto de ayuda: se deja sin cambios porque no altera ninguna regla ni comportamiento |
| `erpec_acceptance/matrix.py` | Fila de aceptación para PayPhone | Se añade una fila para DEUNA con sus pruebas |

Sin migraciones de datos: PayPhone conserva sus modelos, rutas y credenciales.

## Qué existe (módulos)

| Módulo | Contenido |
|---|---|
| `erpec_deuna` | Configuración privada por organización, pago por contrato, cola y conciliación, webhook y retorno públicos, vistas y menús |
| `erpec_selfservice_deuna` | Puente que añade DEUNA como canal del autoservicio (se instala solo si están ambos módulos) |
| `erpec_deuna_invoice` | Cobro DEUNA sobre facturas de clientes y registro de su cobranza (DCI26-02) |
| `erpec_selfservice` | Campo `gateway`, catálogo de canales y selector; no depende de DEUNA |
| `erpec_provision` | `_settle_confirmed_payment` y `_payment_contract_digest`, compartidos por PayPhone y DEUNA |

Menús ERP EC, solo administración: **Configurar DEUNA** y **Pagos DEUNA**.

## Cómo operar (solo Sandbox)

1. **Configurar DEUNA**: cargar la clave API y el secreto API de Sandbox, el punto de venta asignado a este producto, el dominio público HTTPS (sin IP ni ruta) y un secreto de webhook de al menos 32 caracteres. Los tres secretos se guardan cifrados y no se vuelven a mostrar.
2. Registrar en el Portal de Negocios de DEUNA la **URL del webhook** que muestra la configuración y, como valor del encabezado indicado, el secreto del webhook. Confirmarlo en la casilla correspondiente. La clave API no es la credencial del webhook.
3. Confirmar que credenciales y punto de venta son de Sandbox y activar el canal. Mientras falte algo, la pantalla muestra «Bloqueado» con la siguiente acción y DEUNA no se ofrece ni genera cobros.
4. **Pagos DEUNA**: crear un pago de un contrato con cobrador DEUNA (`billing_owner = deuna_test`), **Preparar cobro**, **Abrir pago en DEUNA**. Una cola durable crea el cobro; actualizar la pantalla en un minuto.
5. DEUNA notifica por el webhook; el servidor consulta `payment/info` y solo entonces aprueba. La cola concilia el contrato (una sola activación y una sola instancia).
6. Autoservicio: el cliente elige el canal. Sin elección se usa PayPhone. Si el canal elegido deja de estar disponible, el sistema informa y se detiene; no cambia de canal.

## Cobrar una factura de cliente (módulo `erpec_deuna_invoice`, solo Sandbox)

1. En **Configurar DEUNA**, además de lo anterior, elegir el **Diario de cobranza de facturas** (banco o caja de la empresa, con cuenta de pagos pendientes).
2. En la factura contabilizada en USD con saldo, facturación pulsa **Cobrar con DEUNA** (por el saldo pendiente) y luego **Abrir pago DEUNA** y **Consultar pago DEUNA**.
3. Solo tras la confirmación con `payment/info` se registra el cobro y se concilia con la factura, una sola vez. Si la factura cambió o ya se pagó por otra vía, el pago queda en **Revisión necesaria** y no se registra un segundo cobro.

Un cobro de ensayo registra un asiento real en la base donde se ejecute: usar solo bases de pruebas. Para registrar ventas cobradas en el checkout de otra aplicación (incluida DEUNA operada por ella), ver [INTEGRACION_CHECKOUT_EXTERNO.md](INTEGRACION_CHECKOUT_EXTERNO.md).

## Reglas de seguridad que el código impone

- Host de la API fijo (`apis-merchant.qa.deunalab.com`), sin redirecciones y sin campo de URL. No hay ruta a producción.
- Ni el navegador, ni el retorno, ni el cuerpo del webhook acreditan un pago: solo `payment/info` con estado `SUCCESS`, referencia, monto en centavos, `USD`, punto de venta y `transactionId` coincidentes. Cualquier discordancia deja el pago en **Revisión necesaria**, sin reintentos.
- Webhook: ruta con clave aleatoria, credencial propia en encabezado comparada en tiempo constante, cuerpo acotado a 16 KB, respuestas uniformes y registros sin cuerpo, credenciales ni datos del ordenante.
- Un cobro con resultado incierto (timeout en `payment/request`) queda en revisión y nunca se reenvía solo. Un 401/403 devuelve el pago a borrador para corregir la configuración.
- Credenciales, punto de venta y dominio no se pueden cambiar mientras haya pagos abiertos.
- Un pago por contrato; el contrato no se activa sin pago aprobado y conciliado con sus condiciones.

## Pendientes externos y límites (no resueltos aquí)

1. Sandbox respondió HTTP 401 a `payment/info` en la revisión móvil R5: validar credenciales y punto de venta con DEUNA.
2. Registrar el webhook en el Portal de Negocios; hasta entonces no llegan notificaciones. La cola consulta `payment/info` de los cobros preparados durante 24 horas como respaldo, pero no sustituye al webhook.
3. Confirmar con DEUNA el estado final y los campos exactos de `payment/info`, el formato de la vigencia, si el `deeplink` es siempre HTTPS (se rechaza cualquier otro esquema), el host de producción, tarjetas ecommerce, comisiones y fecha de abono.
4. Un pago de prueba aprobado no es evidencia de cobro real. No se afirma homologación.
5. No implementado: devoluciones, QR, código numérico, recurrencia y producción.

## Recuperación y reversión

- Antes de retirar o actualizar: apagar el canal, resolver los pagos abiertos en el Portal de Negocios y conservar base y registros. La cola puede pausarse desactivando la tarea **SK ERP: confirmar y conciliar pagos DEUNA**.
- Un pago en **Revisión necesaria**: consultar el cobro en el Portal de Negocios; si está pagado y coincide, **Consultar pago en DEUNA** lo aprueba; si no, no repetir el cobro sin comprobarlo.
- La desinstalación de `erpec_deuna` se bloquea si hay contratos con cobrador DEUNA. No borrar contratos, pagos ni bases para revertir código; revertir el commit del cierre y restaurar un respaldo en un destino nuevo.
- Los cambios en `erpec_provision` y `erpec_payphone` son una extracción sin cambio de comportamiento; las 32 pruebas de PayPhone pasan sin modificación.

## Verificación

```
MSYS_NO_PATHCONV=1 .venv/Scripts/python.exe scripts/verify-deuna.py
```

Crea una base vacía, instala los módulos, ejecuta las pruebas con respuestas simuladas y la elimina. No llama a DEUNA ni a PayPhone ni usa datos del piloto. Evidencia por fase en `docs/evidencias/DEUEC26/`.

## Estado de las fases

Ver el bloque `paymentChannelsDeunaDEUEC26` del AuditLock y la sección «Resultado de ejecución» del plan.
