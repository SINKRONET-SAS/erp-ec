const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const entries = ['README.md', 'docs/INDICE_DOCUMENTOS.md', 'docs/MATRIZ_CAPACIDADES.md', 'docs/ARQUITECTURA_Y_CONTRATOS.md', 'docs/FACTURACION_LOCAL.md'];

const listDocuments = () => fs.readdirSync(path.join(root, 'docs')).filter(name => name.endsWith('.md')).map(name => 'docs/' + name);

// Ningún documento de primer nivel de docs/ puede quedar sin un enlace que lleve a él desde otro.
function findUnlinked(read, documents) {
  const reached = new Set();
  for (const file of ['README.md', '.github/CODEX_CONTEXT.md', ...documents]) {
    for (const match of read(file).toString('utf8').matchAll(/\[[^\]]*\]\(([^\s)]+)\)/g)) {
      const target = path.posix.normalize(path.posix.join(path.posix.dirname(file), match[1].split('#')[0]));
      if (target !== file) reached.add(target);
    }
  }
  return documents.filter(document => !reached.has(document));
}

// Comprueba las entradas vigentes; las evidencias históricas conservan su contexto temporal.
function verifyProjectState(read = file => fs.readFileSync(path.join(root, file)), documents = listDocuments()) {
  const text = file => {
    const bytes = read(file), decoded = bytes.toString('utf8');
    if (!bytes.equals(Buffer.from(decoded, 'utf8')) || decoded.startsWith('\ufeff')) throw Error('UTF-8 inválido: ' + file);
    return decoded;
  };
  let links = 0;
  for (const file of entries) {
    const content = text(file);
    for (const match of content.matchAll(/\[[^\]]*\]\(([^\s)]+)\)/g)) {
      const target = match[1].split('#')[0];
      if (!target || /^(https?:|mailto:)/.test(target)) continue;
      const resolved = path.posix.normalize(path.posix.join(path.posix.dirname(file), target));
      if (resolved.startsWith('../') || target.includes('\\') || /^[A-Za-z]:|^\//.test(target)) throw Error('Enlace fuera del repositorio: ' + target);
      try { read(resolved); } catch (error) { throw Error('Enlace local ausente en ' + file + ': ' + resolved, {cause: error}); }
      links++;
    }
  }
  const pin = JSON.parse(text('upstream.json'));
  const audit = JSON.parse(text('docs/evidencias/community-audit.json'));
  if (!/^[a-f0-9]{40}$/.test(pin.commit) || pin.commit !== audit.revision) throw Error('Pin Community y auditoría divergentes');
  for (const name of ['l10n_ec', 'l10n_ec_stock', 'l10n_ec_website_sale']) {
    if (audit.requiredModules?.[name]?.license !== 'LGPL-3') throw Error('Localización Community no acreditada: ' + name);
  }
  const unlinked = findUnlinked(read, documents);
  if (unlinked.length) throw Error('Documentos sin enlace entrante: ' + unlinked.join(', '));
  return {links, revision: pin.commit, documents: documents.length};
}
module.exports = {verifyProjectState};
if (require.main === module) {
  try { const result = verifyProjectState(); console.log('Coherencia documental válida: ' + result.links + ' enlaces, pin ' + result.revision + '. No valida funcionamiento.'); }
  catch (error) { console.error('Falló la coherencia documental:', error.message); process.exitCode = 1; }
}
