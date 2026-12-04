'use strict';
// Vista única de las fases, derivada del AuditLock (RULES.md §13). La escribe el sellador y la comprueba el verificador.
// No incluye fechas ni contadores para que el mismo estado produzca siempre el mismo texto.
const FILE = '.github/CODEX_CONTEXT.md';
const START = '<!-- estado:inicio (generado por scripts/seal-auditlock.cjs; no editar) -->';
const END = '<!-- estado:fin -->';

function plans(lock) {
  const blocks = Object.entries(lock).filter(([, value]) => value && typeof value === 'object' && !Array.isArray(value)
    && (value.phaseCompleted !== undefined || value.phases || value.status));
  return [[(lock.planCode || 'raíz') + ' (raíz)', lock], ...blocks];
}

const cell = value => (value === undefined || value === null || value === '' || value === 'none' ? '—' : String(value).replace(/\\/g, '\\\\').replace(/\|/g, '\\|'));

function render(lock) {
  const rows = plans(lock).map(([name, value]) => {
    const plan = typeof value.plan === 'string' && value.plan.startsWith('docs/') ? '[plan](../' + value.plan + ')' : '—';
    return '| ' + [cell(name), cell(value.phaseCompleted), cell(value.phaseInProgress), cell(value.status), plan].join(' | ') + ' |';
  });
  return [START, '', '| Bloque del AuditLock | Fase completada | En curso | Estado | Plan |', '|---|---|---|---|---|', ...rows, '', END].join('\n');
}

function apply(text, lock) {
  const start = text.indexOf(START), end = text.indexOf(END);
  if (start < 0 || end < start || text.indexOf(START, start + 1) >= 0 || text.indexOf(END, end + 1) >= 0) {
    throw Error('El contexto necesita exactamente una pareja de marcas de estado');
  }
  return text.slice(0, start) + render(lock) + text.slice(end + END.length);
}

module.exports = {FILE, render, apply};
