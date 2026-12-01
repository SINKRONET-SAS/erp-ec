# DEUEC26-00 — Gobierno del plan de canales de pago DEUNA

Autorización: solicitud expresa del titular (01-12-2026) de planificar, ejecutar y publicar los canales de pago DEUNA Negocios en el ERP EC. No autoriza llamadas con credenciales reales, producción ni cobros.

Dependencia: gobierno válido (`node scripts/verify-governance.cjs`). Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: crear el plan, los prompts 00 a 06, la entrada en CODEX_CONTEXT.md, la sección del plan maestro y el bloque `paymentChannelsDeunaDEUEC26` del AuditLock, con las fases y compuertas. Registrar las fuentes de solo lectura del repositorio móvil sin copiar IDs, claves, códigos QR ni deeplinks.

Aceptación: plan y prompts presentes, UTF-8 sin BOM, sin mojibake, enlaces locales válidos y gobierno válido. No se afirma implementación, Sandbox ni activación.

Pruebas: `node scripts/verify-governance.cjs`, `node scripts/verify-project-state.cjs`, `node scripts/test-governance.cjs`, revisión de codificación.

Reversión: `git revert` del commit de la fase; sin efectos en datos.

Cierre: sellar DEUEC26-00 con `scripts/seal-auditlock.cjs`, commit `phase: DEUEC26-00 task: ...`.
