# DEUEC26-04 — Webhook y retorno públicos

Autorización: continuidad. Sin llamadas reales.

Dependencia: DEUEC26-03 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: `POST /payment/deuna/webhook` con credencial propia en encabezado, comparación en tiempo constante, límite de tamaño, respuesta uniforme y sin registro del cuerpo; solo `SUCCESS` dispara la consulta a `payment/info` y la conciliación idempotente; fallo de consulta responde 5xx para reintento; canal no disponible responde 404. Retorno público `GET /payment/deuna/return/<referencia>` que informa el estado sin confirmar, y página de pago con el enlace validado (HTTPS y dominio de DEUNA).

Aceptación: credencial ausente o inválida, referencia inválida, estado no final, pago ya aprobado, monto distinto y consulta fallida tienen respuestas y efectos definidos; el retorno no aprueba pagos.

Pruebas HTTP con el servidor de pruebas de Odoo; verificación de que ningún dato personal queda en logs ni tablas.

Reversión: rutas nuevas, retirables con el módulo.

Cierre: sellar DEUEC26-04, commit `phase: DEUEC26-04 task: ...`.
