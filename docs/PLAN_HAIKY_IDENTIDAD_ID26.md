# Plan Haiky ID26 — Identidad propia e instancia de producción local

Fecha: 2026-12-04. Estado: cierre en `.vscode/AuditLock.json`, bloque `productIdentityID26`.
Código: `ID26`. Prompt: `.github/prompts/ERPEC26-ID26-00.md`. Complementa a ERPEC26; no cierra ni reabre sus fases.

## Origen y autorización

El titular señaló que el ERP está construido sobre Odoo Community y no es una suscripción a Odoo, y que sus clientes no deben ser dirigidos a suscribirse. Después pidió ejecutar: (1) crear una instancia de producción con la marca; (2) revisar direcciones `/odoo`, correos salientes, portal de clientes y funciones que ofrezcan compras o créditos de Odoo; (3) conservar los avisos de licencia y créditos.

Autoriza: crear la instancia local nueva y el módulo, y probar. No autoriza: commit ni push, tocar las instancias existentes, publicar en Internet, desplegar en Render ni elegir licencia.

## Entrega

| Pieza | Qué hace |
|---|---|
| `addons/erpec_identity` | Acceso, portal, correos, menú de usuario, aplicación instalable y ajustes con marca propia; oculta ofertas de la edición de pago; bloquea los servicios de pago externos; página pública `/erpec/licencias` con créditos, LGPL v3 y código fuente de la revisión usada |
| `scripts/create-production.py` | Instancia `produccion` (puerto 8269) con base, rol, copia de módulos y clave propios; sin módulos de operador; sin registro público |
| `scripts/set-production-password.py` | El titular define la contraseña del administrador sin que se muestre ni se guarde |
| `scripts/supervisor-windows.py`, `purge-test-databases.py` | Reconocen y protegen la instancia nueva |

## Revisión pedida (punto 2)

| Superficie | Resultado |
|---|---|
| Acceso | Sin enlace «Powered by Odoo»; enlace a licencias y créditos |
| Portal del cliente | Pie lateral y pie de página con la marca propia |
| Correos | Diseños de notificación, restablecimiento, aviso de dispositivo nuevo, invitación (en español) y bienvenida sin publicidad |
| Compras y créditos | Sin botones «Upgrade», sin aplicaciones de pago ni tienda de terceros, opciones «Enterprise» ocultas, complementos IAP, SMS, correo postal, autocompletado, Unsplash y OdooBot retirados de producción y sus direcciones bloqueadas |
| Aplicación instalable | Nombre, colores e iconos propios |
| Administrador de bases | Redirige al acceso cuando el listado está desactivado |
| Direcciones `/odoo` | **Sin cambio.** El prefijo está fijado en el enrutador del núcleo; cambiarlo exige modificar el núcleo y revisar cada actualización |

## Créditos y licencia (punto 3)

No se retira ningún archivo ni aviso de licencia del núcleo. El «Acerca de» de Ajustes conserva los créditos y se añade la página pública de licencias. Esto no es un dictamen legal: no se revisaron las condiciones de marca de Odoo S.A.

## Límites

- Quedan textos del núcleo traducidos que nombran a Odoo en ayudas puntuales (por ejemplo, la de las claves API) y los avisos internos de error de la interfaz.
- Instalar después nuevas capacidades puede reinstalar complementos automáticos del núcleo; sus direcciones siguen bloqueadas. Tras instalar o actualizar, ejecutar la actualización de `erpec_identity`.
- La instancia es local. No hay dominio publicado, correo saliente configurado, logotipo ni datos de empresa.
- La tarea «ERPEC Supervisor» carga la instancia nueva al reiniciarse.

## Reversión

Detener el proceso de `produccion` y retirar su carpeta, base y rol (solo mientras no tenga datos reales). El módulo no altera las instancias existentes.

## Resultado de ejecución (04-12-2026)

- La primera suite completa dio 2 fallos propios: con el sitio web instalado, `/erpec/licencias` respondía 500 y el acceso perdía el enlace. Corregido; la suite repetida dio 916 pruebas, 0 fallos, 0 errores y 3 omisiones.
- `produccion` se actualizó con respaldo, sin desfase de esquema: acceso 200 con enlace a licencias, `/erpec/licencias` 200, registro público 404.
- Evidencia: [revision.json](evidencias/ID26/revision.json). La revisión visual se hizo en una copia desechable, antes de la corrección del sitio web.
- El titular pidió después el commit y el push a la rama `codex/erpec26-implementacion`.
- CodeQL señaló en el pull request cuatro comprobaciones de texto sobre el dominio del proveedor (avisos 11 a 14). Ninguna validaba un destino de confianza; se reescribieron para comparar el nombre de host o buscar el texto de forma explícita. 27 pruebas de identidad y sitio web, 0 fallos.
- La revisión automática del pull request señaló, y se reprodujo con el supervisor real y pasos simulados, que durante la creación de la instancia el supervisor podía matar la instalación. `create-production.py` mantiene ahora la marca de mantenimiento hasta terminar y la conserva si falla. La instancia ya creada no se vio afectada.
