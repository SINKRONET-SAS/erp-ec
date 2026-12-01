# DEUEC26-05 — Exposición frontend y selector de canal

Autorización: continuidad. RULES §8: lo implementado debe ser visible y operable.

Dependencia: DEUEC26-04 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: vistas y menús ERP EC de configuración y pagos DEUNA (solo administración) con bloqueos legibles y siguiente acción; botón para consultar un pago; en `erpec_selfservice`, catálogo de canales del servidor, campo `gateway` (PayPhone por defecto), selector que solo ofrece canales disponibles, mensaje de bloqueo cuando el canal elegido no está disponible y progreso del pago por canal; puente `erpec_selfservice_deuna` que añade DEUNA sin que `erpec_selfservice` dependa de `erpec_deuna`.

Aceptación: sin `gateway` se conserva PayPhone; con elección explícita disponible se respeta; con elección no disponible se bloquea con mensaje y no se sustituye por otro canal; DEUNA nunca aparece mientras no esté disponible.

Pruebas: catálogo, creación con cada elección, canal no disponible, estado de la solicitud por canal, renderizado de vistas y plantillas.

Reversión: puente desinstalable; la columna `gateway` conserva `payphone` por defecto.

Cierre: sellar DEUEC26-05, versiones de manifiesto, commit `phase: DEUEC26-05 task: ...`.
