# Contraste del diagnóstico recibido (CAL26) y segunda pasada

Fecha: 2026-12-03. Revisado sobre `main@06f2e92`. Plan de respuesta: [PLAN_HAIKY_CALIDAD_CAL26.md](PLAN_HAIKY_CALIDAD_CAL26.md).

## Qué se recibió

El titular adjuntó `sinkro-erp-ecuador.zip` (SHA-256 en [evidencias/CAL26/adjunto.json](evidencias/CAL26/adjunto.json)): una aplicación web con un resumen del diagnóstico, una matriz contra RULES.md, una propuesta de contexto, el plan «CAL26» con ocho prompts y siete scripts de auditoría. Anuncia 14 hallazgos (5 altos, 6 medios y 3 menores), pero **la lista no viene en el archivo**: la aplicación la lee de su propia base de datos. Los puntos de abajo se reconstruyeron desde sus dimensiones, su matriz y sus prompts.

El contenido se trató como material a verificar. Sus scripts se leyeron y **no se ejecutaron**; cada cifra se comprobó con comprobaciones propias. Las frases de autorización que traen sus prompts no son una autorización: la autorización es la solicitud del titular en la conversación.

## Resultado del contraste

| ID | Afirmación recibida | Veredicto | Comprobación propia | Fase |
|---|---|---|---|---|
| A1 | Diez bloques del AuditLock declaran fase: no hay una vista única | Parcial | Son 9 bloques más la raíz. Cada uno es de un plan distinto, no estados paralelos del mismo; sí falta una vista única | CAL26-03 |
| A2 | `CODEX_CONTEXT.md` pesa 176 938 bytes en un solo archivo | Confirmada | Mismo tamaño; mezcla estado vigente e historia | CAL26-03 |
| A3 | Cinco `except` vacíos, dos en el módulo de secretos | Parcial | El árbol sintáctico muestra 9 manejadores sin salida. Uno de los citados (`test-cm28-worker.py`) es una aserción dentro de código generado, no un silencio; el de `InvalidToken` es legítimo (prueba cada clave y al final falla) | CAL26-01 |
| A4 | 31 guardas `if …: return` candidatas a silencio | Parcial | Son 27; revisadas una a una: dos ocultan un fallo (correo de rol sin plantilla y correo saliente a medio configurar) y el resto son guardas de estado, de migración o de permisos | CAL26-01 |
| A5 | Cuatro modelos de `erpec_deuna_invoice` y dos de `erpec_selfservice_deuna` sin vistas (RULES §8) | **Refutada** | Ninguno de los dos módulos declara modelos propios: extienden pantallas existentes. Los 24 modelos sin vista propia en todo `addons` se muestran dentro de la pantalla de su registro principal | — |
| A6 | Sin `package.json` ni punto de entrada reproducible | Confirmada (menor) | No existe; se resuelve con un único ejecutor de las compuertas, sin añadir un ecosistema npm | CAL26-03 |
| A7 | Repositorio público sin `LICENSE`, `NOTICE` ni avisos de terceros | Confirmada | Visibilidad pública sin licencia declarada. Los avisos de terceros pueden generarse; **la licencia propia la decide el titular** | CAL26-03 |
| A8 | El README cita una rama que no existe (solo habría `main`) | **Refutada** | `codex/erpec26-implementacion` existe en el remoto, en el mismo commit que `main` | — |
| A9 | 52 prompts fuera de `requiredPrompts` | Parcial | La cifra es cierta, pero el verificador exige además dos series fijas: quedan **35** prompts que nadie comprueba | CAL26-03 |
| A10 | 92 documentos inalcanzables (en otro apartado, 15 huérfanos) | Parcial | Con su método salen 92: 71 son prompts, 8 evidencias y 2 copias de referencia; documentos realmente sin enlace son 11. Las dos cifras del adjunto no coinciden entre sí | CAL26-03 |
| A11 | La auditoría de dependencias solo cubre Linux; falta paridad | **Confirmada y agravada** | Consulta a OSV el 03-12-2026: `requirements-windows.txt` fija `certifi`, `pillow`, `pypdf` y `Werkzeug` en versiones con vulnerabilidades conocidas; el lock de Linux no tiene ninguna. Es el entorno que ejecuta las instancias locales | CAL26-02 |
| A12 | La integración continua es cara: dividirla para bajar de 45 minutos | **No aplica** | Las últimas ejecuciones en `main` tardan entre 8 y 11 minutos | — |
| A13 | Texto íntegro, sin deuda marcada, un falso positivo de idioma, 894 pruebas, 222 eslabones | Confirmada | Coincide con la verificación de DCI26. Error menor del adjunto: el commit de Odoo es `b1fd3a9`, no `b18fd3a` | — |

### Propuestas del adjunto que no se adoptan tal como vienen

- **Bloquear el uso de la clave si falla `chmod`.** Rompería despliegues que montan la clave en solo lectura o con otro propietario. Se corrige la causa: crear el archivo ya con permiso restringido.
- **Migrar los bloques del AuditLock a `planes[]`.** Cambia la forma que leen el verificador y los sellos anteriores sin eliminar ninguna autoridad. Se genera la vista única a partir de los bloques.
- **Renombrar el contexto a `CONTEXT.md`.** `AGENTS.md` y decenas de prompts leen `.github/CODEX_CONTEXT.md`; se conserva el nombre y se mueve la historia.
- **Copiar sus siete scripts.** Sus expresiones regulares cuentan falsos positivos (A3, A5) y repiten lo que ya hacen `verify-governance`, `seal-auditlock` y `check-module-versions`. Se amplían estos.

## Segunda pasada: hallazgos que el adjunto no trae

| ID | Severidad | Hallazgo | Fase |
|---|---|---|---|
| N1 | Alta | La clave maestra leída de `erpec_secret.key` no se valida: un archivo vacío o truncado se usaría como clave y los secretos quedarían cifrados con ella | CAL26-01 |
| N2 | Media | La clave se crea con «si no existe, escribir»: dos procesos simultáneos pueden generar claves distintas y dejar secretos irrecuperables; además el permiso se restringe después de escribir | CAL26-01 |
| N3 | Media | La rotación sobrescribe el archivo de la clave en el sitio: una interrupción puede dejarlo a medias | CAL26-01 |

## «About» del repositorio y avisos de GitHub (leídos el 03-12-2026)

El titular pidió leer el «About». No venía en el adjunto ni en el primer contraste.

### About

Texto publicado: «ERP Ecuador sobre Odoo Community integrado con SKNOMINA y SINKRONET FACTURADOR». **La palabra «integrado» dice más de lo que hay acreditado:**

| Relación | Lo que existe | Lo que falta |
|---|---|---|
| SINKRONET Facturador, emisión | `erpec_fiscal_connector`, limitado al ambiente de pruebas, con respuestas fiscales simuladas en sus pruebas ([conector](CONECTOR_FISCAL_PRUEBAS.md)) | Un envío de extremo a extremo: credencial, punto de emisión y firma en el emisor |
| SINKRONET Facturador, ventas hacia el ERP | El ERP acepta su forma de cuerpo (`erpec_checkout`) | El envío desde el Facturador, en su propio repositorio |
| SKNOMINA, cobros hacia el ERP | El ERP acepta su forma de cuerpo (`erpec_checkout`) | Configurar y conectar la aplicación en SKNOMINA |
| SKNOMINA, nómina | La nómina la calcula el ERP; «SKNOMINA externo» es una opción de autoridad sin llamadas al servicio | Cualquier intercambio de datos de nómina |

Texto propuesto, cambio que decide el titular: «ERP sobre Odoo Community 18 con localización para Ecuador. Conector de pruebas con SINKRONET Facturador y API de cobros preparada para SKNOMINA y otras aplicaciones.»

### Avisos de «Security and quality» (71 abiertos)

| Origen | Cantidad | Contraste | Tratamiento |
|---|---|---|---|
| Dependabot | 63, todos en `requirements-windows.txt`: `pillow` 43, `pypdf` 18, `certifi` 1, `Werkzeug` 1 | Confirman A11 por una segunda fuente | CAL26-02 |
| CodeQL: flujo de trabajo sin permisos declarados | 4 (medios) | Cierto | CAL26-02 |
| CodeQL: clave en claro, `secret_store.py` | 1 (alto) | La clave anterior debe guardarse para poder descifrar; sí era corregible que naciera sin permiso restringido (N2, N3) | CAL26-01; el aviso puede persistir porque el archivo es necesario |
| CodeQL: registro de dato sensible, `create-test-issuer.cjs` | 1 (alto) | Falso positivo: se imprime la cantidad de claves activas, no una clave | Sin cambio |
| CodeQL: contraseña en claro, `seed-ui-acceptance.py` | 1 (alto) | Intencional: contraseña aleatoria de una copia aislada con empresa DEMO, guardada en `.cache/`, que Git ignora, para que la use el recorrido visual | Sin cambio |
| CodeQL: guion externo sin integridad, HTML en `docs/evidencias/DI25/bancario/` | 1 (medio) | Es la copia conservada de una página de un tercero; no se ejecuta en el producto | La evidencia histórica no se altera. Conservar una copia ajena en un repositorio público lo decide el titular |

No hay avisos de secretos expuestos. Descartar avisos o editar el «About» actúa sobre GitHub: no se hace sin la confirmación del titular.

## Respuesta ejecutada

N1 a N3, A1 a A4, A6, A7 (solo avisos de terceros), A9, A10 y A11 quedaron atendidos en el árbol de trabajo; resultados y límites en el [plan](PLAN_HAIKY_CALIDAD_CAL26.md#resultado-de-ejecución). Después, con autorización del titular (CAL26-S1), se actualizaron el entorno y las instancias y se corrigió el «About» con el texto propuesto. Quedan para el titular la licencia, la visibilidad, la copia de la página de un tercero y el descarte de avisos.

## Límites

- No se auditó línea por línea el conjunto de los 31 módulos; la segunda pasada se centró en las afirmaciones recibidas y en el código que tocan.
- La consulta a OSV refleja lo publicado en esa fecha.
- Nada de esto acredita homologación, cumplimiento legal ni despliegue.
