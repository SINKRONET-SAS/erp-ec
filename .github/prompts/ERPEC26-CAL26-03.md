# CAL26-03 — Mantenimiento del gobierno

Autorización: solicitud del titular (03-12-2026) de verificar el diagnóstico adjunto, actualizar el plan si es aplicable y realizar una segunda pasada. No autoriza commit ni push, instalar o descargar paquetes, tocar instancias vivas, elegir licencia, cambiar la visibilidad, usar credenciales reales ni modificar repositorios fuente.

Dependencia: CAL26-02 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CALIDAD_CAL26.md antes de modificar.

Tareas:
1. A2: dejar en .github/CODEX_CONTEXT.md solo el estado vigente (máximo 8 KB) y mover la historia literalmente a .github/HISTORIAL.md.
2. A1: el sellador escribe en el contexto la vista única de fases derivada del AuditLock.
3. A9: registrar todos los prompts y hacer que el verificador rechace uno sin registrar.
4. A6: un único ejecutor de las compuertas de gobierno, usado también por la integración continua.
5. A7 y A10: avisos de terceros generados desde las fuentes del repositorio (sin elegir licencia) e índice de documentos sin enlace.

Aceptación: historia conservada byte a byte, contexto dentro del límite, verificadores sin diferencias y ningún prompt sin registrar.

Pruebas: pruebas de gobierno y de los generadores nuevos; verificador de proyecto.

Reversión: revertir los archivos de la fase; sin migraciones de datos.

Cierre: sellar CAL26-03 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas. El commit espera la autorización del titular.
