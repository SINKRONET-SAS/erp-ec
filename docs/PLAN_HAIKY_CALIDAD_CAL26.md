# Plan Haiky CAL26 — Calidad y mantenimiento, con segunda pasada

Fecha: 2026-12-03.
Estado: `completado` (cierre de cada fase en `.vscode/AuditLock.json`, bloque `diagnosticQualityCAL26`).
Código: `CAL26`. Prompts: `.github/prompts/ERPEC26-CAL26-00.md` a `-04.md`. Complementa a ERPEC26 y a DCI26; no cierra ni reabre sus fases.

## Origen y autorización

El titular pidió verificar el diagnóstico y los hallazgos del adjunto `sinkro-erp-ecuador.zip` y, si es aplicable, actualizar el plan y realizar una segunda pasada.

Autoriza: verificar, planificar, corregir y probar en este árbol de trabajo. **No** autoriza: commit ni push, descargar o instalar paquetes, tocar instancias vivas, elegir licencia, cambiar la visibilidad del repositorio, usar credenciales reales ni modificar repositorios fuente.

Contraste completo: [DIAGNOSTICO_CONTRASTADO_CAL26.md](DIAGNOSTICO_CONTRASTADO_CAL26.md). Se adopta lo confirmado o parcial (A1–A4, A6, A7, A9–A11) y lo hallado en la segunda pasada (N1–N3). A5, A8 y A12 no generan trabajo. El titular pidió además leer el «About»: el contraste incluye su texto y los avisos de «Security and quality».

## Fases y compuertas

| Fase | Entrega | Compuerta |
|---|---|---|
| CAL26-00 | Contraste, plan, prompts, contexto y AuditLock | `node scripts/verify-governance.cjs` válido |
| CAL26-01 | Clave maestra (N1–N3 y permisos) y silencios reales (A3, A4) | Pruebas que fallan sin la corrección; módulos afectados sin fallos |
| CAL26-02 | Paridad de dependencias Windows/Linux, auditoría de ambas (A11) y permisos mínimos del flujo de integración continua | Verificador de paridad sin diferencias; consulta de vulnerabilidades sin hallazgos |
| CAL26-03 | Contexto vigente separado de la historia, estado generado por el sello, prompts registrados, ejecutor único, índice y avisos de terceros (A1, A2, A6, A7, A9, A10) | Pruebas de gobierno; historia conservada byte a byte; verificadores sin diferencias |
| CAL26-04 | Segunda pasada sobre el cambio, suite integrada completa, gobierno y cierre | Suite sin fallos; UTF-8; `git diff --check` |
| CAL26-S1 | Con autorización posterior: `.venv`, instancias, «About» y publicación | Suite sin fallos con las versiones nuevas; contabilidad sin cambios; sin desfase; integración continua aprobada |

## Decisiones

1. **Una sola autoridad de gobierno.** Se amplían `verify-governance.cjs` y `seal-auditlock.cjs`; no se crea una segunda cadena de auditoría.
2. **La clave se crea de forma atómica y con permiso restringido desde el origen**, en vez de bloquear cuando `chmod` falla. La rotación escribe archivos nuevos ya restringidos y reemplaza los anteriores de forma atómica.
3. **La historia no se edita.** Se mueve literalmente a `.github/HISTORIAL.md` y se comprueba su huella.
4. **El estado del contexto se deriva del sello** (RULES §13): lo escribe el sellador antes de calcular las huellas.
5. **La licencia propia sigue sin elegirse.** Los avisos de terceros son un inventario, no un dictamen legal.

## Exposición frontend (RULES §8)

CAL26 no añade funciones de usuario. El único cambio visible es el motivo registrado en el rol de pago cuando falta la plantilla de correo.

## Reversión

Cada fase es revertible como cambio de archivos; no hay migración de datos. La historia movida se recupera concatenando de nuevo el contexto y el historial.

## Pendientes externos

- Instalar en `.venv` las versiones corregidas y reiniciar las instancias requiere autorización.
- Licencia propia y visibilidad del repositorio: decisión del titular.
- Texto del «About», avisos de CodeQL que se quieran descartar y la copia de la página de un tercero en las evidencias: decisión del titular.

## Resultado de ejecución

Fases 00 a 04 ejecutadas el 03-12-2026; evidencias en `docs/evidencias/CAL26/`.

| Comprobación | Resultado |
|---|---|
| Suite integrada completa, base desechable | 902 pruebas, 0 fallos, 0 errores, 3 omisiones (894 antes; 8 nuevas) |
| Compuertas de gobierno (`run-governance-gates`) | 11 correctas |
| Versiones de módulos | `erpec_secrets` 18.0.2.0.1 y `erpec_payroll` 18.0.1.15.3; 31 módulos coherentes |
| Vulnerabilidades publicadas (OSV, 03-12-2026) | Ninguna en los dos archivos de dependencias |
| Integridad de texto y secretos | Sin hallazgos en lo cambiado |

Límites:

- La suite se ejecutó con las versiones **anteriores** de `.venv`; las nuevas de Windows no se han instalado ni probado en Windows (Linux ya las usa en la integración continua).
- El flujo de integración continua modificado no se ha ejecutado: requiere commit y push.
- Los avisos de GitHub siguen abiertos hasta publicar; el de la clave en `secret_store.py` puede persistir.
- Ninguna instancia local se reinició ni se actualizó.

### CAL26-S1 — autorización posterior, 03-12-2026

El titular pidió corregir los pendientes, verificar y, sin regresiones, publicar en `main`. Sustituye los límites anteriores sobre dependencias, instancias y publicación.

| Comprobación | Resultado |
|---|---|
| `.venv` | Seis paquetes actualizados (los cinco previstos y `soupsieve`, que seguía atrasado); 85 instalados sin vulnerabilidades conocidas |
| Suite integrada con las versiones nuevas | 902 pruebas, 0 fallos, 0 errores, 3 omisiones |
| Fundador | Ensayo sobre copia y aplicación con respaldo; 28 módulos; contabilidad sin cambios |
| Demo, a y b | Actualizadas con respaldo y sin desfase de esquema |
| «About» | Corregido con el texto del contraste |

Sin respuesta del titular, y por tanto sin cambios: licencia propia, visibilidad, copia de la página de un tercero y descarte de avisos. Evidencia: [fase-S1](evidencias/CAL26/fase-S1.json).

Publicación (`51d3e6e`): integración continua aprobada en la rama y en `main`; avisos de Dependabot de 63 a 0 y de análisis de código de 8 a 5. Dos de esos cinco los introdujo este cambio y se corrigen en CAL26-S1.R1; los otros tres esperan decisión del titular.
