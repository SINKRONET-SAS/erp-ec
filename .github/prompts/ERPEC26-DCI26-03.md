# DCI26-03 — Entrada de checkouts externos: aplicaciones, claves, bandeja e idempotencia

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-02 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Crear `erpec_checkout` con aplicaciones por empresa (apagadas por defecto), clave mostrada una sola vez y guardada solo como SHA-256, autoridad fiscal, diarios, producto e impuestos, pasarelas y perfil de contrato.
2. Crear la bandeja `erpec.checkout.order` con unicidad por referencia, clave de idempotencia y transacción de pasarela, huella del contenido y correlationId.
3. Validar el contrato 1.0 (cliente, ítems, pagos, importes con dos decimales, documento externo) con mensajes en español y códigos estables.
4. Aplicar límites: tamaño, solicitudes por minuto y cupos del plan contratado de la instancia.

Aceptación: sin clave válida o con la aplicación apagada no se crea nada; la misma solicitud devuelve el mismo registro; la misma referencia con otro contenido responde conflicto.

Pruebas: pruebas ORM de contrato, claves, permisos, aislamiento entre empresas, idempotencia y cuotas.

Reversión: apagar las aplicaciones; conservar la bandeja; `git revert` del commit.

Cierre: sellar DCI26-03 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-03 task: ...`.
