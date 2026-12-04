const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const phaseState = require('./phase-state.cjs');
const root = path.resolve(__dirname, '..');
const hash = value => crypto.createHash('sha256').update(value).digest('hex');

function safePath(relative) {
  if (typeof relative !== 'string' || /^[A-Za-z]:/.test(relative) || relative.includes('\\') || relative.split('/').includes('..') || path.isAbsolute(relative)) {
    throw Error('Ruta de gobierno no permitida: ' + relative);
  }
  const absolute = path.resolve(root, relative);
  if (!absolute.startsWith(root + path.sep)) throw Error('Ruta fuera del repositorio: ' + relative);
  return absolute;
}

function read(relative) {
  const absolute = safePath(relative);
  if (process.argv.includes('--git')) {
    return require('child_process').execFileSync('git', ['show', 'HEAD:' + relative], { cwd: root });
  }
  if (!fs.realpathSync(absolute).startsWith(fs.realpathSync(root) + path.sep)) throw Error('Enlace fuera del repositorio');
  return fs.readFileSync(absolute);
}

function list(directory) {
  if (process.argv.includes('--git')) {
    return require('child_process').execFileSync('git', ['ls-tree', '--name-only', 'HEAD', directory + '/'], { cwd: root, encoding: 'utf8' })
      .split('\n').filter(Boolean).map(name => path.posix.basename(name));
  }
  return fs.readdirSync(safePath(directory));
}

// `lister` enumera una carpeta; con un lector propio (pruebas) solo se comprueba el registro de prompts si se entrega.
function verifyGovernance(reader = read, lister = reader === read ? list : null) {
  const readSafe = relative => { safePath(relative); return reader(relative); };
  const decode = (bytes, name) => {
    const text = bytes.toString('utf8');
    if (!bytes.equals(Buffer.from(text, 'utf8')) || text.startsWith('\ufeff')) throw Error('Codificación inválida: ' + name);
    return JSON.parse(text);
  };
  const current = decode(readSafe('.vscode/AuditLock.json'), '.vscode/AuditLock.json');
  let lock = current;
  let location = '.vscode/AuditLock.json';
  const visited = new Set();
  let links = 0;
  while (true) {
    if (visited.has(location)) throw Error('Ciclo en la cadena de gobierno');
    visited.add(location);
    if (lock.status === 'genesis') {
      if (location !== 'docs/evidencias/AuditLock.genesis.json' || lock.phaseCompleted !== null || lock.previousAuditLockSnapshot) {
        throw Error('Génesis inválido');
      }
      break;
    }
    if (typeof lock.updatedAt !== 'string' || !Number.isFinite(Date.parse(lock.updatedAt))) throw Error('Fecha inválida');
    const previous = readSafe(lock.previousAuditLockSnapshot);
    if (hash(previous) !== lock.previousAuditLockHash) throw Error('Hash del predecesor inválido: ' + location);
    if (hash(Buffer.concat([previous, Buffer.from(lock.updatedAt, 'utf8')])) !== lock.signature) throw Error('Firma inválida: ' + location);
    location = lock.previousAuditLockSnapshot;
    lock = decode(previous, location);
    links++;
  }
  if (!current.validationChecks?.length || !current.filesModified?.length) throw Error('Lock sin evidencia');
  // Solo los entregables actuales se contrastan con disco: los históricos pueden tener versiones posteriores.
  for (const file of current.filesModified) {
    const bytes = readSafe(file), text = bytes.toString('utf8');
    if (!bytes.equals(Buffer.from(text, 'utf8')) || text.startsWith('\ufeff')) throw Error('Codificación inválida: ' + file);
    if (hash(bytes) !== current.fileHashes[file]) throw Error('Entregable modificado sin actualizar evidencia: ' + file);
  }
  // El registro del sello es la única lista de prompts exigidos; entre un eslabón y el siguiente no puede encoger.
  const required = new Set(current.requiredPrompts || []);
  const before = decode(readSafe(current.previousAuditLockSnapshot), current.previousAuditLockSnapshot);
  const dropped = (before.requiredPrompts || []).filter(prompt => !required.has(prompt));
  if (dropped.length) throw Error('El registro de prompts no puede encoger: ' + dropped.join(', '));
  for (const prompt of required) readSafe(prompt);
  if (lister) {
    const unregistered = lister('.github/prompts').filter(name => name.endsWith('.md'))
      .map(name => '.github/prompts/' + name).filter(prompt => !required.has(prompt));
    if (unregistered.length) throw Error('Prompts sin registrar en requiredPrompts: ' + unregistered.join(', '));
  }
  if (current.contextContract) {
    const bytes = readSafe(phaseState.FILE);
    if (bytes.length > current.contextContract.maxBytes) {
      throw Error('El contexto vigente excede ' + current.contextContract.maxBytes + ' bytes: ' + bytes.length);
    }
    const text = bytes.toString('utf8');
    if (phaseState.apply(text, current) !== text) throw Error('La vista de fases del contexto no coincide con el AuditLock');
  }
  return {links, prompts: required.size};
}
module.exports = {verifyGovernance, safePath};
if (require.main === module) {
  try {
    const result = verifyGovernance();
    console.log('Gobierno válido: ' + result.links + ' eslabones hasta génesis, entregables UTF-8 y ' + result.prompts + ' prompts. No valida funcionamiento.');
  } catch (error) {
    console.error('Falló la validación de gobierno:', error.message);
    process.exitCode = 1;
  }
}
