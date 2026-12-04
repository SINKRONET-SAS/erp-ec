# MNT26-02 — División de archivos grandes

Autorización: solicitud del titular (04-12-2026) de verificar el diagnóstico actualizado, actualizar el gobierno del plan y realizar una segunda pasada. No autoriza commit, push, tocar instancias vivas, elegir licencia ni descartar avisos.

Dependencia: MNT26-01 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_MANTENIMIENTO_MNT26.md antes de modificar.

Tareas:
1. Dividir `erpec_payroll/models.py`, `erpec_payroll/annex_rdep.py`, `erpec_fiscal_sri/models.py` y `erpec_workspace/retention_reference_data.xml` conservando definiciones, orden e identificadores.
2. Demostrar la equivalencia por árbol sintáctico y por registros.

Aceptación: Ningún archivo propio sobre 40 KB; suite sin fallos; sin desfase de esquema.

Reversión: cambio de archivos, sin migración de datos.
