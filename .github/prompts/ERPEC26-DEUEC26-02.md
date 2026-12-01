# DEUEC26-02 — Módulo erpec_deuna: configuración privada y cliente HTTP

Autorización: continuidad. Todo con respuestas simuladas; ninguna llamada a DEUNA.

Dependencia: DEUEC26-01 firmado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md antes de modificar.

Tareas: crear `addons/erpec_deuna` con el modelo de configuración por organización (clave API, secreto API y secreto del webhook cifrados con `erpec_secrets`; punto de venta; encabezado del webhook; dominio público HTTPS sin IP; confirmaciones de Sandbox y de webhook registrado; expiración opcional), con estado y motivo de bloqueo en español y siguiente acción. Cliente HTTP con host fijo de Sandbox, sin redirecciones, tiempos acotados, sin registrar cuerpos ni cabeceras, con códigos de error estables y validación de solicitud (referencia menor a 20 caracteres, monto con dos decimales, detalle de 1 a 50 caracteres, formato enlace).

Aceptación: la clave nunca se lee en claro desde la interfaz ni se guarda en texto; la configuración incompleta no permite habilitar; no existe campo de URL de API; 401/403 y timeouts distinguidos; datos personales del ordenante no se conservan.

Pruebas: modelo y cliente con `requests` simulado (solicitud válida/ inválida, 401, timeout, respuesta no JSON, host o esquema inesperados).

Reversión: módulo nuevo; desinstalar si no hay pagos.

Cierre: sellar DEUEC26-02, versión de manifiesto y huella de esquema registradas (`scripts/check-module-versions.py --write`), commit `phase: DEUEC26-02 task: ...`.
