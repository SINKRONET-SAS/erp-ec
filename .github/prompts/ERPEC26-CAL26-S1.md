# CAL26-S1 — Dependencias locales, instancias, «About» y publicación

Autorización: el titular citó (03-12-2026) los pendientes «Lo que falta» del cierre de CAL26 y pidió «corregir, luego verificar y si no existen regresiones, commit y push a main». Cubre actualizar `.venv` con las versiones fijadas, actualizar y reiniciar las instancias locales con respaldo, corregir el «About» con el texto propuesto, commit y push a `main`. El titular no respondió las decisiones de licencia, visibilidad, copia de la página de un tercero ni descarte de avisos: no se tocan.

Dependencia: CAL26-04 sellada. Leer RULES.md, .github/CODEX_CONTEXT.md, docs/PLAN_HAIKY_ERPEC26.md y docs/PLAN_HAIKY_CALIDAD_CAL26.md antes de modificar.

Tareas:
1. Guardar la lista de versiones de `.venv`, detener supervisor e instancias en mantenimiento e instalar solo las cinco versiones fijadas.
2. Ejecutar la suite integrada completa con las versiones nuevas; ante una regresión, restaurar las anteriores y no publicar.
3. Fundador: ensayo sobre copia y aplicación con respaldo (`scripts/install-deuna.py --plan CAL26`). Demo, a y b: `scripts/update-instance.py` con respaldo y control de desfase.
4. Devolver el supervisor a su tarea programada y comprobar las cuatro instancias.
5. Corregir el «About», sellar, publicar en la rama de trabajo, comprobar la integración continua y avanzar `main`.

Aceptación: sin fallos en la suite ni en las compuertas; contabilidad del fundador sin cambios; sin desfase de esquema; integración continua aprobada.

Reversión: `scripts/restore-cm28-instance.py --report <informe>` para datos y código; versiones anteriores de `.venv` desde la lista guardada; «About» anterior anotado en la evidencia.
