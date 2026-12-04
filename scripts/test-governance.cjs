const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const {verifyGovernance, safePath} = require('./verify-governance.cjs');
const hash = b => crypto.createHash('sha256').update(b).digest('hex');
const encode = x => Buffer.from(JSON.stringify(x));
function fixture() {
  const files = new Map();
  const genesis = 'docs/evidencias/AuditLock.genesis.json';
  files.set(genesis, encode({status:'genesis',phaseCompleted:null}));
  const previous = 'docs/evidencias/previous.json';
  const link = name => ({updatedAt:'2026-09-21T00:00:00Z', previousAuditLockSnapshot:name,
    previousAuditLockHash:hash(files.get(name)),
    signature:hash(Buffer.concat([files.get(name), Buffer.from('2026-09-21T00:00:00Z')]))});
  const registered = [...Array.from({length:9}, (_, i) => '.github/prompts/ERPEC26-'+String(i).padStart(2,'0')+'.md'),
    ...Array.from({length:8}, (_, i) => '.github/prompts/ERPEC26-DI25-'+String(i).padStart(2,'0')+'.md')];
  files.set(previous, encode({...link(genesis), requiredPrompts: registered}));
  files.set('example.md',Buffer.from('Ejemplo'));
  files.set('.vscode/AuditLock.json', encode({...link(previous),filesModified:['example.md'],
    fileHashes:{'example.md':hash(files.get('example.md'))},validationChecks:['ensayo'],requiredPrompts:registered}));
  for(let i=0;i<9;i++) files.set('.github/prompts/ERPEC26-'+String(i).padStart(2,'0')+'.md',Buffer.from('Prompt'));
  for(let i=0;i<8;i++) files.set('.github/prompts/ERPEC26-DI25-'+String(i).padStart(2,'0')+'.md',Buffer.from('Prompt'));
  const read = p => {if(!files.has(p))throw Error('Ausente: '+p);return files.get(p);};
  return {files,read};
}
test('recorre todos los enlaces y exige los prompts registrados',()=>{assert.deepEqual(verifyGovernance(fixture().read),{links:2,prompts:17});});
test('rechaza alteración de un ancestro',()=>{const x=fixture();x.files.set('docs/evidencias/AuditLock.genesis.json',Buffer.from('{}'));assert.throws(()=>verifyGovernance(x.read),/predecesor/);});
test('rechaza entregable alterado',()=>{const x=fixture();x.files.set('example.md',Buffer.from('Cambio'));assert.throws(()=>verifyGovernance(x.read),/Entregable/);});
test('rechaza prompt faltante',()=>{const x=fixture();x.files.delete('.github/prompts/ERPEC26-DI25-07.md');assert.throws(()=>verifyGovernance(x.read),/Ausente/);});
test('rechaza un registro de prompts que encoge respecto del sello anterior',()=>{const x=fixture();const p='.vscode/AuditLock.json';const l=JSON.parse(x.files.get(p));l.requiredPrompts=l.requiredPrompts.slice(1);x.files.set(p,encode(l));assert.throws(()=>verifyGovernance(x.read),/no puede encoger.*ERPEC26-00/);});
test('rechaza rutas externas y separadores alternativos',()=>{for(const p of ['../secreto','C:/secreto','docs/../secreto','docs\\..\\secreto'])assert.throws(()=>safePath(p));});
test('rechaza enlace circular incluso sin firma válida',()=>{const x=fixture();const p='.vscode/AuditLock.json';const l=JSON.parse(x.files.get(p));l.previousAuditLockSnapshot=p;x.files.set(p,encode(l));assert.throws(()=>verifyGovernance(x.read),/predecesor|Ciclo/);});
const phaseState = require('./phase-state.cjs');
const promptNames = files => directory => [...files.keys()].filter(name => name.startsWith(directory + '/')).map(name => name.slice(directory.length + 1));
const relock = (x, change) => { const p='.vscode/AuditLock.json'; const lock=JSON.parse(x.files.get(p)); change(lock); x.files.set(p, encode(lock)); return lock; };
test('rechaza un prompt sin registrar', () => {
  const x=fixture();
  assert.equal(verifyGovernance(x.read, promptNames(x.files)).prompts, 17);
  x.files.set('.github/prompts/ERPEC26-XX-01.md', Buffer.from('Prompt'));
  assert.throws(() => verifyGovernance(x.read, promptNames(x.files)), /sin registrar.*XX-01/);
  relock(x, lock => { lock.requiredPrompts.push('.github/prompts/ERPEC26-XX-01.md'); });
  assert.equal(verifyGovernance(x.read, promptNames(x.files)).prompts, 18);
});
test('exige que la vista de fases del contexto coincida con el AuditLock', () => {
  const x=fixture();
  const lock=relock(x, value => { value.contextContract={maxBytes:4096}; value.bloqueUno={phaseCompleted:'A1', plan:'docs/PLAN.md'}; });
  const context = text => x.files.set(phaseState.FILE, Buffer.from(text));
  context(phaseState.apply('# Contexto\n\n' + phaseState.render({}) + '\n', lock));
  assert.equal(verifyGovernance(x.read).links, 2);
  relock(x, value => { value.bloqueUno.phaseCompleted='A2'; });
  assert.throws(() => verifyGovernance(x.read), /vista de fases/);
  context('# Sin marcas\n');
  assert.throws(() => verifyGovernance(x.read), /marcas de estado/);
});
test('rechaza un contexto vigente demasiado grande', () => {
  const x=fixture();
  const lock=relock(x, value => { value.contextContract={maxBytes:100}; });
  x.files.set(phaseState.FILE, Buffer.from(phaseState.render(lock)));
  assert.throws(() => verifyGovernance(x.read), /excede 100 bytes/);
});
test('la vista de fases no depende de fechas ni contadores', () => {
  const lock={planCode:'P', phaseCompleted:'P-1', updatedAt:'2026-01-01T00:00:00Z', uno:{phaseCompleted:'U-1', phaseInProgress:'none', status:'a|b'}};
  const view=phaseState.render(lock);
  assert.equal(view, phaseState.render({...lock, updatedAt:'2027-01-01T00:00:00Z', validationChecks:['x']}));
  assert.match(view, /\| uno \| U-1 \| — \| a\\\|b \| — \|/);
});
test('la vista de fases escapa las barras invertidas antes que las barras verticales', () => {
  const view=phaseState.render({uno:{phaseCompleted:'A\\|B', status:'c\\d'}});
  assert.ok(view.includes('| uno | A\\\\\\|B | — | c\\\\d | — |'), view);
});
