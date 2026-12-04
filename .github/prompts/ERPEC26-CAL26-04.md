# CAL26-04 — Segunda pasada, verificación integral y cierre

Autorización: solicitud del titular (03-12-2026) de verificar el diagnóstico adjunto, actualizar el plan si es aplicable y realizar una segunda pasada. No autoriza commit ni push, instalar o descargar paquetes, tocar instancias vivas, elegir licencia, cambiar la visibilidad, usar credenciales reales ni modificar repositorios fuente.

Dependencia: CAL26-03 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CALIDAD_CAL26.md antes de modificar.

Tareas:
1. Revisar el cambio completo buscando errores, regresiones, duplicaciones, silencios y mojibake; corregir y repetir.
2. Ejecutar la suite integrada completa, las compuertas de gobierno, versiones, UTF-8 y git diff --check.
3. Completar resultados y límites en el plan, el contraste, el contexto y el AuditLock; cerrar el bloque.

Aceptación: todas las compuertas ejecutadas y registradas con su resultado real; pendientes declarados.

Pruebas: .venv/Scripts/python.exe scripts/test-integrated.py y el ejecutor de gobierno.

Reversión: revertir los archivos de la fase; sin migraciones de datos.

Cierre: sellar CAL26-04 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas. El commit espera la autorización del titular.
