# Contraste del diagnóstico actualizado (MNT26) y segunda pasada

Fecha: 2026-12-04. El adjunto mide `main@3c50164`. Plan de respuesta: [PLAN_HAIKY_MANTENIMIENTO_MNT26.md](PLAN_HAIKY_MANTENIMIENTO_MNT26.md). Ronda anterior: [contraste CAL26](DIAGNOSTICO_CONTRASTADO_CAL26.md).

## Qué se recibió

`sinkro-erp-ecuador (1).zip` (huella en [evidencias/MNT26/adjunto.json](evidencias/MNT26/adjunto.json)): la misma aplicación web de la ronda anterior con cifras nuevas, matriz contra RULES.md y un plan «MNT26» de cinco fases. Anuncia 7 hallazgos abiertos, pero **la lista tampoco viene en el archivo** (la aplicación la lee de su base de datos): los puntos se reconstruyeron desde sus dimensiones, su matriz y sus prompts.

El contenido se trató como material a verificar. Se extrajo fuera del repositorio, sus scripts **no se ejecutaron** y cada cifra se comprobó con mediciones propias. Las frases de autorización de sus prompts no autorizan nada; vale la solicitud del titular en la conversación: verificar, actualizar el gobierno del plan y hacer una segunda pasada.

## Resultado del contraste

| ID | Afirmación recibida | Veredicto | Comprobación propia | Tratamiento |
|---|---|---|---|---|
| B1 | El AuditLock pesa 210 226 bytes, con 749 huellas y 245 comprobaciones | Confirmada | Mismo tamaño y mismos recuentos | Ver B2 |
| B2 | Dejar en el sello solo las huellas de la fase y bajar de 60 KB | **No se adopta** | El verificador contrasta con disco únicamente los entregables del sello vigente: mover las huellas históricas dejaría esos archivos sin comprobación. La validación completa tarda menos de un segundo | — |
| B3 | Dos series de prompts escritas a mano en `verify-governance.cjs` (17 nombres) | Confirmada | Los 17 prompts fuera de `requiredPrompts` son exactamente esas series | MNT26-01 |
| B4 | Tres archivos propios por encima de 60 KB | Confirmada | 80 625, 70 699 y 65 346 bytes; además `annex_rdep.py` con 53 903. `at.xsd` (70 KB) es del SRI y no se toca | MNT26-02 |
| B5 | 29 documentos de `docs/` sin enlace entrante | Confirmada con otra cifra | 57 de 99 sin enlace Markdown; 46 fuera de evidencias y referencias | MNT26-03 |
| B6 | Archivar los 107 prompts «ejecutados» | **No se adopta** | No todos se ejecutaron: ERPEC26-04 es parcial y 05–08 están pendientes; el sello y los documentos citan sus rutas | — |
| B7 | Repositorio público sin licencia (`license: null`, 1 357 archivos) | Confirmada | API de GitHub y recuento de Git. El README ya declara que la licencia propia requiere decisión | Titular |
| B8 | Tres avisos de análisis de código abiertos; Dependabot en cero | Confirmada | Avisos 8, 2 y 1, con la misma clasificación que en CAL26; Dependabot 0 y secretos 0 | Sin cambio; descartar es decisión del titular |
| B9 | Copia de una página de un tercero en `docs/evidencias/DI25/bancario/` | Confirmada | Sin cambios desde CAL26 | Titular |
| B10 | Calibrar su arnés de auditoría (falsos positivos) | No aplica | Ese arnés no está en el repositorio | — |
| B11 | 31 módulos, 112 scripts, 212 documentos `.md`, 21 planes, 107 prompts, 902 pruebas en `3c50164` | Confirmada | Coincide con Git y con el cierre de CAL26 | — |
| B12 | Datos erróneos | Corregidos aquí | El commit de Odoo es `b1fd3a9`, no `b18fd3a` (error repetido de la ronda anterior); `THIRD_PARTY.md` pesa 5 938 bytes, no 5 137 | — |

## Segunda pasada: hallazgos que el adjunto no trae

| ID | Severidad | Hallazgo | Tratamiento |
|---|---|---|---|
| M1 | Media | El núcleo deja abierto el registro público (`b2c`) y los aprovisionadores no lo cerraban: cualquiera podía crear una cuenta en una instancia de cliente nueva | Corregido para instancias nuevas (MNT26-01) |
| M2 | Media | La pantalla de acceso publicada en `pruebas.erpsk.com` (instancia `a`) y la demo local muestran «Crear una cuenta» | Cerrado después en ambas, con autorización del titular ([evidencia](evidencias/MNT26/registro-publico.json)) |
| M3 | Media | El cambio de identidad ID26, aún sin publicar, fallaba con sitio web instalado (error 500 en licencias y enlace ausente en el acceso). Lo detectó la suite completa | Corregido y probado |

## Límites

- No se auditó línea por línea el conjunto de módulos.
- Los avisos de GitHub reflejan lo publicado el 04-12-2026; el árbol local tiene cambios sin publicar.
- Nada de esto acredita homologación, cumplimiento legal ni despliegue.
