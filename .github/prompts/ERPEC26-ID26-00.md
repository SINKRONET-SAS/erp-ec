# ID26-00 — Identidad propia e instancia de producción local

Autorización: el titular pidió (04-12-2026) crear una instancia de producción con su marca, revisar direcciones `/odoo`, correos salientes, portal de clientes y funciones de compra o créditos de Odoo, y conservar los avisos de licencia y créditos. No autoriza commit, push, publicación, despliegue ni cambios en las instancias existentes.

Dependencia: CAL26 sellado. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_IDENTIDAD_ID26.md antes de modificar.

Tareas:
1. Crear `addons/erpec_identity` sin modificar el núcleo ni retirar avisos de licencia.
2. Crear la instancia `produccion` con recursos propios, sin módulos de operador, sin registro público y sin guardar la contraseña del administrador.
3. Comprobar en una copia desechable el acceso, el menú, los ajustes, las aplicaciones y el portal.
4. Suite integrada completa, con y sin sitio web.

Aceptación: sin fallos en la suite; créditos y licencia accesibles sin sesión; sin ofertas de pago visibles en lo revisado; instancias existentes sanas.

Reversión: retirar la instancia nueva y el módulo.
