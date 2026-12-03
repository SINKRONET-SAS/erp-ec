# DCI26-04 — Procesamiento: cliente, venta, factura, cobranza y autoridad fiscal

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-03 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Resolver el cliente por tipo y número de identificación dentro de la empresa sin sobrescribir datos existentes.
2. Generar orden de venta y factura (o factura directa según la aplicación), exigir coincidencia exacta de totales, contabilizar y registrar la cobranza con el registrador compartido, todo atómico.
3. Autoridad `erp`: emisión nativa SRI opcional y separada de la contabilización; autoridad `external`: exigir comprobante y clave de acceso y bloquear emisión nativa y envío al Facturador.
4. Dejar en `blocked` con motivo y siguiente acción cualquier caso no admitido; permitir reproceso idempotente.
5. Derivar el estado informado de la emisión real: en cola no es autorizada.

Aceptación: una solicitud produce a lo sumo una venta, una factura y un cobro; los fallos no dejan registros a medias; no se emite con datos que el motor no admite.

Pruebas: pruebas de totales con IVA 15 % y 0 %, descuentos, duplicados, concurrencia lógica, bloqueos, emisión con certificado sintético sin llamadas al SRI y autoridad externa.

Reversión: apagar las aplicaciones; revisar y conciliar lo registrado con notas de crédito nativas; nunca borrar asientos.

Cierre: sellar DCI26-04 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-04 task: ...`.
