# DEUEC26-03 — Pago DEUNA: estados, confirmación y conciliación idempotente

Autorización: continuidad. Respuestas simuladas.

Dependencia: DEUEC26-02 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: modelo de pago por contrato (referencia interna de 18 caracteres, importes, estados borrador/cola/preparado/confirmando/aprobado/revisión), `billing_owner = deuna_test`, bloqueo de `action_activate` sin pago aprobado y conciliado, preparación en cola durable sin reenviar un cobro incierto, confirmación únicamente con `payment/info` (estado `SUCCESS`, referencia, monto en centavos, `USD` y punto de venta), conciliación con `_settle_confirmed_payment`, cron de cola y de consulta acotada de pagos preparados, y bloqueo de cambios de credenciales con pagos abiertos.

Aceptación: ni el navegador ni RPC aprueban; un duplicado no vuelve a conciliar ni a provisionar; monto, referencia, moneda o POS distintos nunca activan; un cobro con contrato cambiado queda en revisión.

Pruebas: activación única, doble notificación, discrepancias por campo, estados no finales, contrato modificado, permisos de escritura, organización distinta.

Reversión: sin datos previos; desinstalación bloqueada con pagos.

Cierre: sellar DEUEC26-03, commit `phase: DEUEC26-03 task: ...`.
