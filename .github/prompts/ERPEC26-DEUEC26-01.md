# DEUEC26-01 — Auditoría de acoplamiento a PayPhone y extracción de la conciliación

Autorización: continuidad de DEUEC26-00. Sin producción ni cobros.

Dependencia: DEUEC26-00 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Diagnóstico a verificar con `grep`: dónde el ERP asume PayPhone (`erpec_payphone`, `erpec_selfservice`, plantillas, pruebas, `billing_owner`), qué parte de `erpec.payphone.payment._reconcile` es lógica de contrato y no de pasarela.

Tareas: (1) documentar la matriz de acoplamiento en `docs/DEUNA_LOCAL.md`; (2) extraer a `erpec.subscription._settle_confirmed_payment()` (módulo `erpec_provision`) la fijación de fechas relativas, `action_activate` y la solicitud de instancia; (3) hacer que `erpec_payphone` la use sin cambiar su comportamiento observable.

Aceptación: PayPhone, aprovisionamiento y autoservicio sin regresión; ningún estado paralelo nuevo; función pública de PayPhone conservada.

Pruebas: pruebas de `erpec_payphone`, `erpec_provision`, `erpec_suite` y `erpec_selfservice` en base aislada (`scripts/verify-payphone.py` y la suite integrada). Comparar resultados antes y después.

Reversión: `git revert`; la extracción no cambia esquema.

Cierre: documentar resultados reales, sellar DEUEC26-01, commit `phase: DEUEC26-01 task: ...`.
