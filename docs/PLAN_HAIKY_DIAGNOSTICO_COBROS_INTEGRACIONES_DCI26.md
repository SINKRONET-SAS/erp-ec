# Plan Haiky DCI26 — Diagnóstico integral, cobros DEUNA e integraciones de checkout externo

Fecha: 2026-12-03.
Estado: `implementado y verificado localmente; validación externa pendiente` (el cierre de cada fase está en `.vscode/AuditLock.json`, bloque `diagnosticIntegrationsDCI26`).
Código: `DCI26`. Prompts: `.github/prompts/ERPEC26-DCI26-00.md` a `-06.md`. Complementa al plan ERPEC26; no cierra ni reabre ninguna de sus fases.

## Origen y autorización

El titular pidió un diagnóstico integral (regresiones, bugs, mojibake), considerando que el ERP parte de Odoo Community con adaptaciones para Ecuador; disponer el canal de pagos DEUNA; prever integraciones para que el ERP EC genere la factura cuando el pago se cierra en el checkout de otra aplicación (SINKRONET Facturador en `sinkroniq-mobile`, SKNOMINA en `nuevo_nomina`, u otros sistemas de los clientes) registrando la venta y la cobranza; desplegar el plan de respuesta, implementación y mejora con su gobierno; ejecutar todos sus prompts; revisar y corregir; cerrar el gobierno; y hacer commit y push a `main`.

Esta solicitud autoriza implementar, probar localmente y publicar en el repositorio del ERP. **No** autoriza: llamadas con credenciales reales, producción, cobros reales, instalar o actualizar módulos en las instancias vivas, ni modificar los repositorios fuente (`sinkroniq-mobile` y `nuevo_nomina` se leen en modo de solo lectura).

## Diagnóstico

Resultado completo, método y evidencia: [DIAGNOSTICO_INTEGRAL_DCI26.md](DIAGNOSTICO_INTEGRAL_DCI26.md).

| ID | Tipo | Severidad | Hallazgo | Fase |
|---|---|---|---|---|
| H1 | Error | Alta | El webhook DEUNA lee el cuerpo sin conservarlo; si Odoo reintenta la petición por concurrencia, la notificación se pierde con HTTP 400 | DCI26-01 |
| H2 | Error | Media | Al renovar con un canal distinto al de una renovación pendiente, el autoservicio devuelve en silencio la del otro canal | DCI26-01 |
| H3 | Robustez | Media | La cola del conector fiscal no aísla cada trabajo: un fallo inesperado detiene el lote completo | DCI26-01 |
| H4 | Brecha | Alta | DEUNA solo cobra contratos del servicio; no cobra facturas de clientes del ERP | DCI26-02 |
| H5 | Experiencia | Baja | La página de retorno de DEUNA no ofrece volver al origen | DCI26-02 |
| H6 | Brecha | Alta | No existe una entrada para registrar venta, factura y cobranza de un checkout cerrado en otra aplicación | DCI26-03 a -05 |
| H7 | Gobierno y seguridad | Alta | El repositorio es público y la documentación lo declara privado | DCI26-00 (se documenta; la visibilidad la decide el titular) |
| H8 | Límite | Informativa | La emisión nativa solo admite comprador con RUC o cédula, IVA 0 %/15 %/exento/no objeto y régimen general | DCI26-03 (se bloquea con mensaje, no se improvisa) |
| H9 | Integridad | Sin defecto | No hay mojibake propio en los archivos versionados | — |
| H11 | Error | Alta | Una línea facturada desde Ventas (producto y descripción en dos líneas) o de más de 300 caracteres hace fallar el XML nativo y no se puede emitir | DCI26-04 |
| H12 | Robustez | Alta | Un error no previsto al aplicar un cobro detiene las colas de DEUNA y PayPhone; los cobros siguientes no se procesan | DCI26-06 |
| H13 | Error | Media | SKNOMINA fecha el comprobante en UTC: entre las 19:00 y las 24:00 de Ecuador envía el día siguiente y el checkout quedaría detenido | DCI26-06 |
| H14 | Gobierno | Media | Un entregable quedó con finales de línea CRLF en disco: el sello guardó una huella que la verificación `--git` de la integración continua habría rechazado | DCI26-06 |
| H10 | Externo | Bloqueado | DEUNA: Sandbox respondió 401, webhook sin registrar y producción sin confirmar; las instancias vivas requieren actualización autorizada | — |

## Decisiones de arquitectura

1. **La autoridad contable y de cobranza del ERP EC es el ERP EC** (RULES §11). Un checkout externo no escribe asientos: entrega un hecho de venta y cobro, y el ERP lo registra con sus reglas.
2. **Una sola autoridad fiscal por comprobante.** Cada aplicación de origen declara `authority`: `erp` (el ERP emite ante el SRI) o `external` (el origen ya emitió: el ERP registra venta, asiento y cobro con la referencia del comprobante ajeno y **bloquea** su propia emisión y el envío al Facturador).
3. **Módulo propio `erpec_checkout`** para la entrada externa, apagado por defecto y por aplicación. Compatible con el contrato `1.0` que ya consumen SKNOMINA y el Facturador (mismos encabezados, cuerpo y respuesta), con su propia ruta `/erpec/integrations/v1/`. Lo específico de un producto es un perfil que se activa expresamente (`snf26r1`), no una deducción implícita.
4. **Vínculos explícitos** (RULES §12): la aplicación y su empresa se identifican por la clave de la aplicación, nunca por el correo o el RUC recibidos. El cliente se busca por tipo y número de identificación **dentro de esa empresa**; los datos existentes no se sobrescriben.
5. **Idempotencia persistente** (RULES §12): referencia externa y clave de idempotencia únicas por aplicación, huella del contenido, y unicidad de la transacción de pasarela. La misma solicitud devuelve el mismo registro; la misma referencia con otro contenido devuelve 409. La huella excluye la fecha de emisión (los orígenes la recalculan en cada reintento). Única excepción: una solicitud `blocked`, que no produjo efectos, puede corregirse reenviándola con la misma referencia, pasarela, transacción e importe.
6. **Importes sin ajuste silencioso.** El total calculado por el ERP debe coincidir al centavo con lo cobrado; si no coincide, la orden queda `blocked` con el motivo y sin venta ni asiento a medias.
7. **Estados sin paralelismo** (RULES §4): el estado fiscal que se informa se **deriva** de la emisión o del trabajo fiscal; la bandeja solo guarda el avance comercial (`received`, `blocked`, `completed`). Una factura en cola no es una factura autorizada.
8. **Cobranza con cuenta en tránsito.** El cobro se asienta contra la cuenta de pagos pendientes (la del método de cobro del diario o la predeterminada de la empresa) y se rechaza un método que apunte directo a la cuenta bancaria: el cobro de la pasarela no es todavía un depósito.
9. **DEUNA sobre facturas en módulo aparte `erpec_deuna_invoice`**, que hereda el pago DEUNA existente. Así `erpec_deuna` solo cambia en métodos (sin columnas nuevas en las instancias que ya lo tienen instalado) y el canal conserva una sola implementación de cliente, estados y webhook.
10. **Un solo registrador de cobranza** (`account.move._ec_register_collection` en `erpec_base`) usado por DEUNA y por el checkout externo.

## Contrato de entrada de checkout externo (resumen)

| Operación | Ruta | Notas |
|---|---|---|
| Capacidades | `GET /erpec/integrations/v1/capabilities` | Identidad, empresa, autoridad fiscal y límites de la aplicación |
| Registrar checkout | `POST /erpec/integrations/v1/checkouts` | `Authorization: Bearer`, `Idempotency-Key` obligatoria, `X-Correlation-Id` |
| Consultar | `GET /erpec/integrations/v1/checkouts/<referencia>` | Estado derivado, número, clave de acceso y enlaces cuando existan |
| Documentos | `GET .../checkouts/<referencia>/ride` y `/xml` | Solo con la misma clave y comprobante autorizado |

Detalle y ejemplos: `docs/INTEGRACION_CHECKOUT_EXTERNO.md` (entrega de DCI26-05).

## Fases y compuertas

Cada fase requiere el AuditLock anterior firmado y deja evidencia verificable. Commits `phase: DCI26-0X task: <Y.Z>` (RULES §9). El cierre de una fase solo registra validaciones realmente ejecutadas.

| Fase | Entrega | Compuerta |
|---|---|---|
| DCI26-00 | Gobierno: diagnóstico, este plan, prompts 00 a 06, contexto, plan maestro y AuditLock | `node scripts/verify-governance.cjs` válido |
| DCI26-01 | Correcciones H1, H2 y H3 con pruebas que reproducen cada defecto | Pruebas de `erpec_deuna`, `erpec_selfservice`, `erpec_selfservice_deuna` y `erpec_fiscal_connector` |
| DCI26-02 | `erpec_deuna_invoice`, registrador de cobranza en `erpec_base`, retorno con enlace al origen | Pruebas de cobro de factura, duplicados, discordancias y sin regresión en contratos |
| DCI26-03 | `erpec_checkout`: aplicaciones, pasarelas, bandeja, claves, cuotas y registro de la solicitud | Pruebas de autenticación, idempotencia, aislamiento y límites |
| DCI26-04 | Procesamiento: cliente, venta, factura, cobranza y autoridad fiscal | Pruebas de totales, bloqueos, emisión nativa, autoridad externa y atomicidad |
| DCI26-05 | API HTTP, pantallas y menús, guía de integración y filas de aceptación | Pruebas HTTP de extremo a extremo con los cuerpos de SKNOMINA y Facturador |
| DCI26-06 | Verificación integral, revisión del cambio, mojibake, duplicaciones, versiones, gobierno y cierre; push a `main` | Suite integrada completa, `verify-governance`, UTF-8, `git diff --check`, CI |

## Exposición frontend (RULES §8)

- Menú ERP EC: **Aplicaciones integradas** (configuración, clave, estado y bloqueos con su siguiente acción) y **Checkouts externos** (bandeja con motivo de bloqueo, reproceso y emisión).
- Factura de cliente: botón **Cobrar con DEUNA** y acceso al cobro; en las pantallas de DEUNA, el origen (contrato o factura).
- Retorno público de DEUNA: enlace manual para volver.
- Los bloqueos externos (Sandbox de DEUNA, webhook sin registrar, firma SRI sin configurar, canal apagado) se muestran como texto con la siguiente acción.

## Límites y pendientes externos (no se resuelven aquí)

1. DEUNA: validar credenciales y punto de venta de Sandbox (401 en `payment/info`), registrar el webhook, confirmar campos, estado final, devoluciones y host de producción. El canal sigue siendo **solo Sandbox**.
2. Cambios en `sinkroniq-mobile` y `nuevo_nomina` para apuntar al ERP: son repositorios aparte con sus reglas (RULES §12). Este plan deja el contrato y la guía; no los modifica.
3. Instalar o actualizar módulos en las instancias vivas requiere autorización y respaldo previo.
4. Compradores con pasaporte o identificación del exterior, consumidor final, ICE y regímenes especiales no se emiten con el motor nativo (H8).
5. No se declara homologación ni cumplimiento legal; una venta registrada no acredita autorización del SRI.

## Recuperación y reversión

- Cada fase es un commit independiente reversible con `git revert`.
- `erpec_checkout` y `erpec_deuna_invoice` nacen sin instalar. Para dejar de usarlos: apagar las aplicaciones y el canal, resolver lo abierto y conservar base y registros; no se borran órdenes, facturas ni cobros.
- Las correcciones de DCI26-01 y la extracción de métodos de DCI26-02 no agregan columnas a módulos instalados.

## Resultado de ejecución

Ejecutado el 03-12-2026; evidencias por fase en `docs/evidencias/DCI26/`.

| Fase | Resultado |
|---|---|
| DCI26-00 | Diagnóstico, plan, prompts y gobierno; línea base de 831 pruebas sin fallos |
| DCI26-01 | H1, H2 y H3 corregidos con pruebas que reproducen cada defecto |
| DCI26-02 | `erpec_deuna_invoice`, registrador único de cobranza y retorno con enlace (H4, H5) |
| DCI26-03 | `erpec_checkout`: aplicaciones, claves, cuotas, bandeja e idempotencia (H6) |
| DCI26-04 | Cliente, venta, factura, cobranza y autoridad fiscal; H11 corregido |
| DCI26-05 | API 1.0, pantallas, guía de integración y aceptación |
| DCI26-06 | Revisión final: H12, H13 y H14 corregidos y duplicaciones unificadas (formas de pago SRI, conversión a centavos, errores de concurrencia y ruta base) |

Compuertas finales: suite integrada **894 pruebas, 0 fallos, 0 errores y 3 omisiones** (las tres de tesorería, que exigen la demo sembrada); versiones coherentes en 31 módulos; validaciones locales de gobierno, UTF-8 sin BOM y `git diff --check`.

Publicación: la primera ejecución de la integración continua falló solo en la auditoría de dependencias (CVE-2026-141555 en `lxml-html-clean` 0.4.5; se fijó 0.4.7). La ejecución 47159504913 sobre `c918261` aprobó sus cinco trabajos y `main` avanzó por avance rápido desde `43f2ca0`. El entorno local `.venv` se actualizó después a 0.4.7.

Instalación autorizada (DCI26-S1, 03-12-2026): `erpec_checkout` y `erpec_deuna_invoice` quedaron instalados en `fundador`, sin aplicaciones ni DEUNA activados, con ensayo previo, respaldo y contabilidad sin cambios. `demo`, `a` y `b` no recibieron módulos ni actualización.

Nada de esto acredita funcionamiento contra DEUNA, PayPhone o el SRI reales.
