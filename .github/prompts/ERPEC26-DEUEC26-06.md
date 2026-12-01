# DEUEC26-06 — Verificación integral y cierre

Autorización: continuidad. Se publica con commit y push; sin producción.

Dependencia: DEUEC26-05 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: ejecutar las pruebas de `erpec_deuna`, `erpec_selfservice_deuna`, `erpec_payphone`, `erpec_provision`, `erpec_suite` y `erpec_selfservice` en base aislada; comprobar UTF-8 sin BOM y mojibake en todo lo tocado; `git diff --check`; esquema y versiones (`check-module-versions.py --check`); gobierno. Corregir cualquier hallazgo. Redactar `docs/DEUNA_LOCAL.md` con operación, límites, bloqueos externos y recuperación.

Aceptación: pruebas verdes sin omitir fallos, sin regresión de PayPhone, sin mojibake ni secretos en Git, y distinción explícita entre implementación local y validación externa pendiente de Sandbox.

Pruebas y evidencia: resultados reales en `docs/evidencias/DEUEC26/`. No registrar como aprobado lo que no se ejecutó.

Reversión: ver el plan.

Cierre: documentar resultados, sellar DEUEC26-06, commit `phase: DEUEC26-06 task: ...`, push y revisar la ejecución de CI del SHA publicado.
