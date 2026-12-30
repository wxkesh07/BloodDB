const byId = (id) => document.getElementById(id);
const max = (1n << 64n) - 1n;
let engine;
let handle;

function number(id) {
  const value = byId(id).value.trim();
  if (!/^\d+$/.test(value)) throw Error('Enter a non-negative integer.');
  const result = BigInt(value);
  if (result > max) throw Error('The value exceeds the unsigned 64-bit range.');
  return result;
}

function display(value) {
  byId('result').textContent = JSON.stringify(value, (_, item) => typeof item === 'bigint' ? item.toString() : item, 2);
}

function engineUnavailable(error) {
  engine = undefined;
  handle = undefined;
  byId('controls').disabled = true;
  byId('status').textContent = 'Engine unavailable';
  byId('status-dot').className = 'failed';
  byId('recover').hidden = false;
  byId('rows').textContent = '—';
  byId('elapsed').textContent = '—';
  display({error: error.message});
}

function run(operation, disableOnError = false) {
  try {
    const start = performance.now();
    const response = operation();
    byId('elapsed').textContent = `${(performance.now() - start).toFixed(2)} ms`;
    byId('rows').textContent = engine.blooddb_count(handle).toLocaleString();
    display(response);
  } catch (error) {
    if (disableOnError || error instanceof WebAssembly.RuntimeError) {
      engineUnavailable(error);
    } else {
      display({error: error.message});
    }
  }
}

function allocateDatabase() {
  const nextHandle = engine.blooddb_create();
  if (!nextHandle) throw Error('Database allocation failed.');
  return nextHandle;
}

function onForm(id, operation) {
  byId(id).addEventListener('submit', (event) => {
    event.preventDefault();
    run(operation);
  });
}

onForm('insert', () => {
  const id = number('id');
  const amount = number('amount');
  const category = number('category');
  const inserted = engine.blooddb_insert(handle, id, amount, category);
  return {inserted: Boolean(inserted), id, amount, category};
});

onForm('lookup', () => {
  const id = number('lookup-id');
  const pointer = engine.blood_alloc(16, 16) >>> 0;
  if (!pointer) throw Error('Buffer allocation failed.');
  try {
    const found = engine.blooddb_lookup(handle, id, pointer, pointer + 8);
    if (!found) return {found: false, id};
    const view = new DataView(engine.memory.buffer);
    return {found: true, id, amount: view.getBigUint64(pointer, true), category: view.getBigUint64(pointer + 8, true)};
  } finally {
    engine.blood_free(pointer, 16);
  }
});

onForm('sum', () => {
  const threshold = number('threshold');
  const pointer = engine.blood_alloc(8, 16) >>> 0;
  if (!pointer) throw Error('Buffer allocation failed.');
  try {
    if (!engine.blooddb_sum_checked(handle, threshold, pointer)) {
      throw Error('The sum exceeds the supported range.');
    }
    const sum = new DataView(engine.memory.buffer).getBigUint64(pointer, true);
    return {minimumCategory: threshold, sum};
  } finally {
    engine.blood_free(pointer, 8);
  }
});

byId('seed').addEventListener('click', () => run(() => {
  let inserted = 0;
  for (let i = 0n; i < 10000n; i++) {
    inserted += engine.blooddb_insert(handle, i, (i * 17n) % 1000n, i % 100n);
  }
  return {inserted, attempted: 10000};
}));

byId('reset').addEventListener('click', () => run(() => {
  const replacement = allocateDatabase();
  if (!engine.blooddb_drop(handle)) {
    engine.blooddb_drop(replacement);
    throw Error('Could not release the previous database. Restart the engine.');
  }
  handle = replacement;
  return {reset: true};
}, true));

async function initializeEngine() {
  byId('recover').hidden = true;
  byId('controls').disabled = true;
  byId('status').textContent = 'Loading engine…';
  byId('status-dot').className = '';
  try {
    const response = await fetch('./blooddb.wasm');
    if (!response.ok) throw Error(`WASM module unavailable (${response.status}). Build and serve the module first.`);
    const bytes = await response.arrayBuffer();
    ({exports: engine} = (await WebAssembly.instantiate(bytes, {})).instance);
    engine.__wasm_call_ctors?.();
    handle = allocateDatabase();
    byId('size').textContent = `${(bytes.byteLength / 1024).toFixed(1)} KiB`;
    byId('rows').textContent = '0';
    byId('elapsed').textContent = '—';
    byId('status').textContent = 'WASM engine ready';
    byId('status-dot').className = 'ready';
    byId('controls').disabled = false;
    display({ready: true});
  } catch (error) {
    engineUnavailable(error);
  }
}

byId('recover').addEventListener('click', initializeEngine);
await initializeEngine();
