# Contexto vigente de ERP EC

Solo describe el presente (máximo 8 KB, comprobado por `verify-governance`). La historia está en [HISTORIAL.md](HISTORIAL.md) y la evidencia de cada fase en `docs/evidencias/`.

## Producto

- ERP sobre Odoo Community 18 (revisión fijada en `upstream.json`) con módulos propios `addons/erpec_*`: fiscalidad de Ecuador, nómina, operaciones, contratación, aprovisionamiento y cobros. Sin código Enterprise.
- Desarrollo en Windows nativo con Python 3.12 y PostgreSQL 17; imagen Linux para integración continua y despliegue.

## Autoridades y límites

- El ERP registra contabilidad y cobranza. Hay una sola autoridad fiscal por comprobante (`erp` o `external`); una factura en cola no está autorizada.
- La nómina se calcula en `erpec_payroll`; «SKNOMINA externo» no llama a ningún servicio.
- El conector con SINKRONET Facturador es solo de pruebas. Ninguna aplicación de origen está conectada todavía a la API de cobros.
- DEUNA solo en Sandbox y apagado; sin credenciales reales, cobros ni producción.
- Nada acredita homologación del SRI, cumplimiento legal ni disponibilidad productiva.
- `C:/proyectos web/sinkroniq-mobile` y `C:/proyectos web/nuevo_nomina` son de solo lectura.
- El repositorio `SINKRONET-SAS/erp-ec` es público y la licencia propia no está elegida; ambas decisiones son del titular. Avisos de terceros: [THIRD_PARTY.md](../THIRD_PARTY.md).

## Instancias locales

- `fundador` 8199 (empresa operadora; ejecuta el árbol de trabajo), `demo` 8369 (copia propia de módulos), `a` 8169 y `b` 8170 (árbol de trabajo) y `produccion` 8269 (copia propia, con marca, sin módulos de operador ni registro público). Las mantiene la tarea programada «ERPEC Supervisor», que carga `produccion` al reiniciarse.
- Registro público cerrado en las cinco instancias (04-12-2026, autorizado en `a`, `demo` y `b`). `a` está publicada en `pruebas.erpsk.com`.
- Cargan cambios de código al reiniciarse. Instalar, actualizar o reiniciar requiere autorización; la actualización con respaldo y ensayo usa `scripts/install-deuna.py`.

## Trabajo reciente

- **MNT26** (04-12-2026): contraste del diagnóstico actualizado y segunda pasada. Una sola lista de prompts, cuatro archivos grandes divididos sin cambiar definiciones, documentos indexados con compuerta y registro público cerrado en instancias nuevas. Suite integrada: 916 pruebas sin fallos. Commit y push a la rama de trabajo pedidos por el titular. [Plan](../docs/PLAN_HAIKY_MANTENIMIENTO_MNT26.md) y [contraste](../docs/DIAGNOSTICO_CONTRASTADO_MNT26.md).
- **ID26** (04-12-2026): módulo `erpec_identity` (marca propia y créditos en `/erpec/licencias`) e instancia `produccion`. El prefijo `/odoo` no se cambió. Commit y push a la rama de trabajo pedidos por el titular. [Plan](../docs/PLAN_HAIKY_IDENTIDAD_ID26.md).
- **CAL26** (03-12-2026): contraste de un diagnóstico externo y segunda pasada. Clave maestra atómica, silencios corregidos, dependencias e instancias actualizadas y «About» corregido. [Plan](../docs/PLAN_HAIKY_CALIDAD_CAL26.md) y [contraste](../docs/DIAGNOSTICO_CONTRASTADO_CAL26.md). Publicación en `main` autorizada.
- **DCI26** (03-12-2026): cobros DEUNA para facturas e ingreso de checkouts externos; publicado en `main` (`06f2e92`) e instalado en el fundador. [Plan](../docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md).
- **Plan maestro ERPEC26**: fases 00–03 completadas y 04 parcial, a la espera de validación externa. [Plan](../docs/PLAN_HAIKY_ERPEC26.md) y [capacidades](../docs/MATRIZ_CAPACIDADES.md).

## Cómo validar y sellar

- Compuertas de gobierno: `node scripts/run-governance-gates.cjs`.
- Suite integrada: `.venv/Scripts/python.exe scripts/test-integrated.py` (base desechable; no modificar archivos mientras corre).
- Sellado: `node scripts/seal-auditlock.cjs ETIQUETA cambios.json`, solo con validaciones ejecutadas y textos en LF. El sellador escribe la vista de fases de abajo.
- Todo prompt de `.github/prompts/` debe estar en `requiredPrompts`.

## Pendientes

La lista completa es `pendingChecks` en `.vscode/AuditLock.json`. Dependen del titular o de terceros: validación externa de DEUNA y del SRI, conexión de las aplicaciones de origen en sus repositorios, licencia, visibilidad, copia de una página de un tercero en las evidencias y descarte de avisos de GitHub.

## Estado de las fases

<!-- estado:inicio (generado por scripts/seal-auditlock.cjs; no editar) -->

| Bloque del AuditLock | Fase completada | En curso | Estado | Plan |
|---|---|---|---|---|
| ERPEC26 (raíz) | ERPEC26-03 | ERPEC26-04 | partial-awaiting-external-validation | — |
| taxProcess | TX08 | — | conciliacion-tarifas-instalada-verificada | [plan](../docs/PLAN_HAIKY_IMPUESTOS_SP02.md) |
| diagnosticImprovement | DI25-07 | — | fase07-cerrada-aceptada-24-09-2026 | [plan](../docs/PLAN_HAIKY_DIAGNOSTICO_MEJORA_DI25.md) |
| diagnosticImprovementDI26 | DI26-F | — | plan-DI26-ejecutado-fases-A-F-cerradas | [plan](../docs/PLAN_HAIKY_DIAGNOSTICO_MEJORA_DI26.md) |
| integrationTropicalizationIT26 | IT26-G | — | plan-IT26-ejecutado-fases-A-G-cerradas | [plan](../docs/PLAN_HAIKY_INTEGRACION_TROPICALIZACION_IT26.md) |
| commercialModulesAssetsCM28 | CM28-G | — | completed | — |
| diagnosticContrastDC02 | DC02-B | — | completed | [plan](../docs/PLAN_HAIKY_CONTRASTE_DIAGNOSTICO_DC02.md) |
| regressionRG03 | — | — | local_verified | — |
| integralDiagnosticDI06 | DI06-A | — | second-review-local-runtime-partial | — |
| paymentChannelsDeunaDEUEC26 | DEUEC26-06 | — | completed-local-external-validation-pending | [plan](../docs/PLAN_HAIKY_CANALES_PAGO_DEUNA_DEUEC26.md) |
| diagnosticIntegrationsDCI26 | DCI26-06 | — | completed-local-external-validation-pending | [plan](../docs/PLAN_HAIKY_DIAGNOSTICO_COBROS_INTEGRACIONES_DCI26.md) |
| diagnosticQualityCAL26 | CAL26-S1 | — | completed-installed-local | [plan](../docs/PLAN_HAIKY_CALIDAD_CAL26.md) |
| productIdentityID26 | ID26-00 | — | completed-installed-local | [plan](../docs/PLAN_HAIKY_IDENTIDAD_ID26.md) |
| maintenanceMNT26 | MNT26-03 | — | completed-publication-authorized | [plan](../docs/PLAN_HAIKY_MANTENIMIENTO_MNT26.md) |

<!-- estado:fin -->
