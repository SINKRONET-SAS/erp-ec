# Plan Haiky MNT26 — Mantenimiento, segunda ronda

Fecha: 2026-12-04. Estado: cierre de cada fase en `.vscode/AuditLock.json`, bloque `maintenanceMNT26`.
Código: `MNT26`. Prompts: `.github/prompts/ERPEC26-MNT26-00.md` a `-03.md`. Complementa a ERPEC26 y CAL26; no cierra ni reabre sus fases.

## Origen y autorización

El titular adjuntó un diagnóstico actualizado y pidió «verificar, actualizar artefactos de gobierno del plan y realizar una segunda pasada». Autoriza verificar, planificar, corregir y probar en el árbol de trabajo. **No** autoriza commit ni push, tocar instancias vivas, elegir licencia, cambiar la visibilidad, descartar avisos de GitHub ni usar credenciales reales.

Contraste completo: [DIAGNOSTICO_CONTRASTADO_MNT26.md](DIAGNOSTICO_CONTRASTADO_MNT26.md). Se adopta B3, B4, B5 y M1.

## Fases y compuertas

| Fase | Entrega | Compuerta |
|---|---|---|
| MNT26-00 | Contraste, plan, prompts, contexto y AuditLock | Gobierno válido |
| MNT26-01 | Una sola lista de prompts, que no puede encoger (B3); instancias de cliente nuevas sin registro público (M1) | Prueba negativa del registro; ensayo real del trabajador |
| MNT26-02 | División de cuatro archivos propios sin cambiar definiciones (B4) | Árbol sintáctico y registros idénticos; ningún archivo propio sobre 40 KB; suite sin fallos; sin desfase de esquema |
| MNT26-03 | Documentos alcanzables y compuerta que lo exige (B5); segunda pasada y cierre | Compuertas; suite integrada completa; UTF-8 |

## Decisiones

1. **No se reduce el sello** (B2): la comprobación de entregables históricos vale más que su tamaño.
2. **No se archivan prompts** (B6): hay fases pendientes y rutas selladas.
3. **El plan propio no copia el recibido**: sus fases de decisiones del titular y de avisos quedan como pendientes, sin respuesta inventada.
4. **La división es solo movimiento**: `models.py`, `annex_rdep.py` y `retention_reference_data.xml` conservan nombre, orden de registro e identificadores.

## Exposición frontend (RULES §8)

MNT26 no añade funciones de usuario. El único cambio visible: las instancias de cliente nuevas no ofrecen «Crear una cuenta».

## Reversión

Cada fase se revierte como cambio de archivos; no hay migración de datos.

## Pendientes del titular

Licencia propia y visibilidad del repositorio; copia de la página de un tercero; descarte de los tres avisos de análisis de código; cerrar el registro público de las instancias `a` y demo; commit y publicación.

## Resultado de ejecución (04-12-2026)

| Fase | Resultado |
|---|---|
| MNT26-00 | Contraste, plan, prompts y contexto escritos |
| MNT26-01 | Lista única de prompts con prueba negativa; ensayo real del trabajador correcto, con el registro cerrado |
| MNT26-02 | Cuatro archivos divididos con definiciones y registros idénticos; sin desfase de esquema en las cinco instancias |
| MNT26-03 | Documentos indexados con compuerta; 19 pruebas Node y suite integrada de 916 pruebas sin fallos ni errores (3 omisiones) |

Las fases se implementaron en una misma sesión y se sellaron en orden al cierre; las validaciones corren sobre el árbol completo, no sobre cada estado intermedio. Evidencia: [verificacion.json](evidencias/MNT26/verificacion.json). El titular pidió después el commit y el push a la rama `codex/erpec26-implementacion`.

### Posterior al cierre (04-12-2026)

El titular autorizó cerrar el registro público de `a` (`pruebas.erpsk.com`) y de la demo. Quedó cerrado sin reinicios: `/web/signup` responde 404 y el acceso sigue ofreciendo recuperar la contraseña. La instancia `b` no formaba parte del pedido y lo conserva. [Evidencia](evidencias/MNT26/registro-publico.json).

Después el titular autorizó cerrarlo también en `b`. Las cinco instancias locales responden 404 en `/web/signup` y 200 en el acceso.
