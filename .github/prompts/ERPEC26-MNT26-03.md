# MNT26-03 — Documentos alcanzables, segunda pasada y cierre

Autorización: solicitud del titular (04-12-2026) de verificar el diagnóstico actualizado, actualizar el gobierno del plan y realizar una segunda pasada. No autoriza commit, push, tocar instancias vivas, elegir licencia ni descartar avisos.

Dependencia: MNT26-02 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_MANTENIMIENTO_MNT26.md antes de modificar.

Tareas:
1. Indexar los documentos de primer nivel sin enlace y exigirlo en `verify-project-state.cjs`, con prueba negativa.
2. Revisar el cambio propio, ejecutar la suite completa y las compuertas, y sellar.

Aceptación: Compuertas y suite sin fallos; UTF-8; `git diff --check`.

Reversión: cambio de archivos, sin migración de datos.
