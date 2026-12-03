# DCI26-06 — Verificación integral, cierre de gobierno y publicación

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-05 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Revisar el cambio completo buscando errores, regresiones, duplicaciones, código muerto, textos en inglés al usuario y mojibake; corregir y repetir las pruebas.
2. Ejecutar la suite integrada completa, perfiles, validaciones de gobierno, versiones de módulos, UTF-8 y `git diff --check`.
3. Completar resultados y límites en el plan, el diagnóstico, CODEX_CONTEXT.md y el AuditLock; cerrar el bloque del plan.
4. Publicar la rama y llevar `main` por avance rápido; revisar el resultado de la integración continua.

Aceptación: todas las compuertas ejecutadas y registradas con su resultado real; pendientes externos declarados; `main` publicado.

Pruebas: las anteriores más `.venv/Scripts/python.exe scripts/test-integrated.py`.

Reversión: `git revert` de los commits del plan en un commit nuevo; no reescribir la historia de `main`.

Cierre: sellar DCI26-06 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-06 task: ...`.
