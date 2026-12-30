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

function run(operation) {
  try {
    const start = performance.now();
    const response = operation();
    byId('elapsed').textContent = `${(performance.now() - start).toFixed(2)} ms`;
    byId('rows').textContent = engine.blooddb_count(handle).toLocaleString();
    display(response);
  } catch (error) {
    display({error: error.message});
  }
}

function allocateDatabase() {
  handle = engine.blooddb_create();
  if (!handle) throw Error('Database allocation failed.');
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
  engine.blooddb_drop(handle);
  allocateDatabase();
  return {reset: true};
}));

try {
  const response = await fetch('./blooddb.wasm');
  if (!response.ok) throw Error(`WASM module unavailable (${response.status}). Build and serve the module first.`);
  const bytes = await response.arrayBuffer();
  ({exports: engine} = (await WebAssembly.instantiate(bytes, {})).instance);
  engine.__wasm_call_ctors?.();
  allocateDatabase();
  byId('size').textContent = `${(bytes.byteLength / 1024).toFixed(1)} KiB`;
  byId('rows').textContent = '0';
  byId('status').textContent = 'WASM engine ready';
  byId('status-dot').className = 'ready';
  byId('controls').disabled = false;
} catch (error) {
  byId('status').textContent = 'Engine unavailable';
  byId('status-dot').className = 'failed';
  display({error: error.message});
}
