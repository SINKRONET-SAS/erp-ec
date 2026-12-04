'use strict';
// Punto de entrada único de las compuertas de gobierno, usado también por la integración continua. No requiere Odoo
// ni base de datos. Ejecuta todas aunque una falle y sale con error si alguna falla.
// Uso: node scripts/run-governance-gates.cjs [--git]   (--git contrasta el gobierno contra los bytes de HEAD)
const fs = require('node:fs');
const path = require('node:path');
const cp = require('node:child_process');

const root = path.resolve(__dirname, '..');
const local = path.join(root, '.venv', 'Scripts', 'python.exe');
const python = process.env.ERPEC_PYTHON || (fs.existsSync(local) ? local : 'python');
const node = process.execPath;
const GATES = [
  [node, 'scripts/verify-governance.cjs', ...process.argv.slice(2).filter(item => item === '--git')],
  [node, '--test', 'scripts/test-governance.cjs'],
  [node, 'scripts/verify-project-state.cjs'],
  [node, '--test', 'scripts/test-project-state.cjs'],
  [python, 'scripts/test-di25-demo-runner.py'],
  [python, 'scripts/render-di25-matrix.py', '--check'],
  [python, 'scripts/check-module-versions.py', '--check'],
  [python, 'scripts/check-dependency-parity.py'],
  [python, 'scripts/test-dependency-parity.py'],
  [python, 'scripts/render-third-party.py', '--check'],
  [python, 'scripts/test-di06-calculations.py'],
];

const failed = [];
for (const [command, ...args] of GATES) {
  const label = [command === node ? 'node' : 'python', ...args].join(' ');
  console.log('\n== ' + label);
  const result = cp.spawnSync(command, args, {cwd: root, stdio: 'inherit', env: {...process.env, PYTHONUTF8: '1'}});
  if (result.error) console.error('No se pudo ejecutar: ' + result.error.message);
  if (result.status !== 0) failed.push(label);
}
if (failed.length) {
  console.error('\nCompuertas con fallo (' + failed.length + ' de ' + GATES.length + '):\n- ' + failed.join('\n- '));
  process.exitCode = 1;
} else {
  console.log('\nCompuertas de gobierno correctas: ' + GATES.length + '.');
}
