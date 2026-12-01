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
| `erpec_suite` · catálogo y plan | Mensajes «catálogo de PayPhone» y «cobra por PayPhone» | Solo texto de ayuda; se neutraliza donde corresponde sin cambiar reglas |
| `erpec_acceptance/matrix.py` | Fila de aceptación para PayPhone | Se añade una fila para DEUNA con sus pruebas |

Sin migraciones de datos: PayPhone conserva sus modelos, rutas y credenciales.

## Estado de las fases

Se actualiza en cada cierre. Ver el bloque `paymentChannelsDeunaDEUEC26` del AuditLock.
