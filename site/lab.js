// In-browser lab: loads Pyodide from this site and runs the package's web.py on local files.
const status = document.getElementById('lab-status');
const out = document.getElementById('lab-out');
let py = null;

function say(text, state = 'idle') { status.textContent = text; status.dataset.state = state; }

async function runtime() {
  if (py) return py;
  say('Loading the Python runtime (about 9 MB, first run only)...', 'loading');
  const { loadPyodide } = await import('./pyodide/pyodide.mjs');
  const p = await loadPyodide({ indexURL: new URL('./pyodide/', location.href).href });
  const files = await (await fetch('py/files.json')).json();
  p.FS.mkdirTree('/wpmv/wp_migration_verify');
  for (const f of files) {
    const text = await (await fetch(`py/wp_migration_verify/${f}`)).text();
    p.FS.writeFile(`/wpmv/wp_migration_verify/${f}`, text);
  }
  p.runPython("import sys; sys.path.insert(0, '/wpmv'); import wp_migration_verify.web");
  py = p;
  return py;
}

async function run(label, fn) {
  const buttons = document.querySelectorAll('#try button');
  buttons.forEach(b => { b.disabled = true; });
  try {
    const p = await runtime();
    say(`Running ${label}...`, 'loading');
    const res = fn(p.pyimport('wp_migration_verify.web'));
    const r = res.toJs({ dict_converter: Object.fromEntries });
    res.destroy();
    return r;
  } catch (err) {
    say(`Could not run ${label}: ${err.message || err}`, 'error');
    return null;
  } finally {
    buttons.forEach(b => { b.disabled = false; });
  }
}

function showReport(r, label) {
  if (!r) return;
  out.innerHTML = r.html; // rendered by the package; every value is HTML-escaped in render_html.py
  say(`${label}: exit ${r.exit_code} (${r.result.replace('_', ' ')}). Report below.`);
  out.focus();
}

const bytesOf = async (file) => new Uint8Array(await file.arrayBuffer());
const fetchBytes = async (url) => new Uint8Array(await (await fetch(url)).arrayBuffer());

document.getElementById('t-value').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const text = document.getElementById('tv-in').value;
  if (!text.trim()) { say('Paste a value first.', 'error'); return; }
  const r = await run('check-value', web => web.check_value(text));
  if (!r) return;
  const pre = document.createElement('pre');
  if (r.exit_code === 2) pre.textContent = 'Not serialized PHP data: WordPress stores and returns it as a plain string.';
  else if (r.exit_code === 0) pre.textContent = `Valid: PHP unserialize() accepts these ${r.bytes} bytes.`;
  else {
    pre.textContent = `Broken at byte ${r.error.offset}: ${r.error.message}\n...${r.before}`;
    const caret = document.createElement('span');
    caret.className = 'caret';
    caret.textContent = r.after.slice(0, 1);
    pre.append(caret, `${r.after.slice(1)}...\nWordPress reads this value as false.`);
  }
  out.replaceChildren(pre);
  say(`check-value: exit ${r.exit_code}.`);
});

document.getElementById('t-scan').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const file = document.getElementById('ts-file').files[0];
  if (!file) { say('Choose a dump file, or use the sample dump.', 'error'); return; }
  const data = await bytesOf(file);
  const hosts = document.getElementById('ts-hosts').value;
  showReport(await run('scan-dump', web => web.scan(data, file.name, hosts)), 'scan-dump');
});

document.getElementById('ts-sample').addEventListener('click', async () => {
  const data = await fetchBytes('samples/naive-replace.sql');
  const hosts = document.getElementById('ts-hosts').value;
  showReport(await run('scan-dump', web => web.scan(data, 'naive-replace.sql', hosts)), 'scan-dump (sample)');
});

document.getElementById('t-compare').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  const s = document.getElementById('tc-src').files[0];
  const t = document.getElementById('tc-tgt').files[0];
  const lab = document.getElementById('tc-lab').value;
  let src, tgt, sn, tn;
  if (s && t) { [src, tgt, sn, tn] = [await bytesOf(s), await bytesOf(t), s.name, t.name]; }
  else if (lab) { [src, tgt, sn, tn] = [await fetchBytes('evidence/source.json'), await fetchBytes(`evidence/${lab}.json`), 'source.json', `${lab}.json`]; }
  else { say('Choose both manifest files, or pick a lab manifest.', 'error'); return; }
  showReport(await run('compare', web => web.compare_manifests(src, sn, tgt, tn, '')), 'compare');
});

if (document.getElementById('try').hasAttribute('data-missing')) {
  say('This build does not include the Python runtime; use the CLI instead.', 'error');
  document.querySelectorAll('#try button').forEach(b => { b.disabled = true; });
}
