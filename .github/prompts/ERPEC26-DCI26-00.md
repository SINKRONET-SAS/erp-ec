# DCI26-00 — Gobierno del plan de diagnóstico, cobros e integraciones

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: gobierno válido (`node scripts/verify-governance.cjs`). Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Registrar el diagnóstico con método, evidencia y límites en docs/DIAGNOSTICO_INTEGRAL_DCI26.md.
2. Crear el plan, los prompts 00 a 06, la entrada de CODEX_CONTEXT.md, la sección del plan maestro y el bloque `diagnosticIntegrationsDCI26` del AuditLock.
3. Guardar la línea base de pruebas en docs/evidencias/DCI26/ sin atribuir resultados no ejecutados.
4. Documentar que el repositorio es público y corregir la afirmación contraria; no cambiar su visibilidad.

Aceptación: plan, diagnóstico y prompts presentes, UTF-8 sin BOM, sin mojibake, enlaces locales válidos y gobierno válido. No se afirma ninguna implementación.

Pruebas: `node scripts/verify-governance.cjs`, `node scripts/verify-project-state.cjs`, `node scripts/test-governance.cjs`, revisión de codificación.

Reversión: `git revert` del commit de la fase; sin efectos en datos.

Cierre: sellar DCI26-00 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-00 task: ...`.
