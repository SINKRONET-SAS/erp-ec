# CAL26-01 — Clave maestra y silencios reales

Autorización: solicitud del titular (03-12-2026) de verificar el diagnóstico adjunto, actualizar el plan si es aplicable y realizar una segunda pasada. No autoriza commit ni push, instalar o descargar paquetes, tocar instancias vivas, elegir licencia, cambiar la visibilidad, usar credenciales reales ni modificar repositorios fuente.

Dependencia: CAL26-00 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CALIDAD_CAL26.md antes de modificar.

Tareas:
1. N1: validar la clave leída del archivo igual que la de entorno.
2. N2: crear la clave de forma atómica, con permiso restringido desde el origen; si otro proceso la creó antes, usar la suya.
3. N3: reemplazar el archivo de la clave de forma atómica al rotar; no dejar la clave anterior legible por otros.
4. A3 y A4: dar salida explícita a los silencios reales (supervisor, verificadores DIMM, parámetros de nómina, correo de rol y correo saliente).
5. Contrastar los avisos de CodeQL sobre datos sensibles y corregir solo los ciertos.
6. Revisar usos de lo modificado (RULES §3); sin columnas nuevas ni cambios de contrato público.

Aceptación: cada defecto de la clave tiene una prueba que falla sin la corrección y pasa con ella.

Pruebas: pruebas en base vacía aislada de erpec_secrets, erpec_payroll, erpec_fiscal_sri y erpec_payphone.

Reversión: revertir los archivos de la fase; sin migraciones de datos.

Cierre: sellar CAL26-01 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas. El commit espera la autorización del titular.
