# DCI26-05 — API HTTP, pantallas, guía de integración y aceptación

Autorización: solicitud expresa del titular (03-12-2026) de diagnosticar, planificar, ejecutar, verificar y publicar en `main`. No autoriza credenciales reales, producción, cobros reales, instalar en instancias vivas ni modificar repositorios fuente.

Dependencia: DCI26-04 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md antes de modificar.

Tareas:
1. Publicar `capabilities`, `checkouts` (alta y consulta) y descarga de RIDE/XML autorizados bajo `/erpec/integrations/v1/`, sin sesión, con cuerpo acotado y conservado, respuestas compatibles y errores estructurados con correlationId.
2. Pantallas y menús de aplicaciones y bandeja con bloqueos, reproceso, emisión y acceso a venta, factura y cobro.
3. Escribir docs/INTEGRACION_CHECKOUT_EXTERNO.md para SINKRONET Facturador, SKNOMINA y sistemas genéricos, sin secretos ni afirmar integración activa.
4. Añadir filas de aceptación y actualizar docs/MATRIZ_CAPACIDADES.md y README.md.

Aceptación: los cuerpos que hoy envían SKNOMINA y el Facturador se registran sin cambiar su forma; las vistas compilan y la navegación existente no cambia.

Pruebas: pruebas HTTP de extremo a extremo (autenticación, idempotencia, tamaños, errores, documentos), vistas y matriz de aceptación.

Reversión: apagar las aplicaciones; `git revert` del commit.

Cierre: sellar DCI26-05 con `scripts/seal-auditlock.cjs` registrando solo validaciones ejecutadas, y commit `phase: DCI26-05 task: ...`.
