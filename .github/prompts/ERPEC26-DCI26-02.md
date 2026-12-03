# DCI26-02 — DEUNA para facturas de clientes del ERP

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-01 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Crear en `erpec_base` el registrador único de cobranza `account.move._ec_register_collection`, que exige diario de banco o caja de la empresa con cuenta de cobros en tránsito.
2. Refactorizar `erpec.deuna.payment` solo en métodos de extensión (origen, bloqueo, huella, detalle, validación y conciliación) sin columnas nuevas.
3. Crear `erpec_deuna_invoice`: cobro DEUNA sobre factura de cliente contabilizada en USD por el saldo, un cobro por factura, diario de cobranza configurable, y registro del cobro al aprobarse.
4. Si la factura cambió, ya está pagada o el saldo no coincide al aprobarse, dejar el pago en revisión sin registrar cobranza.
5. Frontend: botón y acceso desde la factura, origen visible en las pantallas DEUNA, y enlace manual de retorno (H5).

Aceptación: el cobro de contratos sigue igual; una aprobación genera exactamente un cobro contable; ningún estado se acredita sin `payment/info`.

Pruebas: pruebas con respuestas simuladas de `erpec_deuna`, `erpec_deuna_invoice` y `erpec_selfservice_deuna`, incluidas vistas, permisos y retorno HTTP.

Reversión: apagar el canal; no desinstalar con cobros registrados; `git revert` del commit.

Cierre: sellar DCI26-02 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-02 task: ...`.
