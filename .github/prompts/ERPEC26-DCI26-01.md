# DCI26-01 — Corrección de defectos del diagnóstico (H1, H2, H3)

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-00 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. H1: el webhook DEUNA debe leer el cuerpo conservándolo para que el reintento automático de Odoo no pierda la notificación; prueba HTTP que simule un fallo de serialización en el primer intento.
2. H2: una renovación pendiente en otro canal no se devuelve en silencio: informar el canal pendiente y la siguiente acción; prueba en ambos sentidos.
3. H3: aislar cada trabajo de la cola del conector fiscal con savepoint, dejar el trabajo fallido en revisión con correlationId y continuar el lote; prueba con un fallo inesperado.
4. Revisar usos de cada método modificado (RULES §3) y que no haya columnas nuevas en módulos instalados.

Aceptación: cada defecto tiene una prueba que falla sin la corrección y pasa con ella; sin cambio de contratos públicos.

Pruebas: pruebas en base vacía aislada de `erpec_deuna`, `erpec_selfservice`, `erpec_selfservice_deuna`, `erpec_payphone` y `erpec_fiscal_connector`.

Reversión: `git revert`; sin migraciones de datos.

Cierre: sellar DCI26-01 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-01 task: ...`.
