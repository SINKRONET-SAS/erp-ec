# CAL26-02 — Paridad y auditoría de dependencias

Autorización: solicitud del titular (03-12-2026) de verificar el diagnóstico adjunto, actualizar el plan si es aplicable y realizar una segunda pasada. No autoriza commit ni push, instalar o descargar paquetes, tocar instancias vivas, elegir licencia, cambiar la visibilidad, usar credenciales reales ni modificar repositorios fuente.

Dependencia: CAL26-01 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CALIDAD_CAL26.md antes de modificar.

Tareas:
1. Alinear en requirements-windows.txt las versiones corregidas que ya usa el lock de Linux; no instalar nada.
2. Añadir un verificador de paridad con pruebas y las excepciones por plataforma escritas.
3. Auditar con pip-audit ambos archivos en la integración continua y ejecutar la paridad en el trabajo de gobierno.
4. Declarar `permissions: contents: read` en el flujo de integración continua.

Aceptación: sin diferencias de versión entre paquetes comunes y sin vulnerabilidades conocidas publicadas para ambos archivos.

Pruebas: verificador y sus pruebas; consulta a OSV de ambos archivos.

Reversión: revertir los archivos de la fase; sin migraciones de datos.

Cierre: sellar CAL26-02 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas. El commit espera la autorización del titular.
