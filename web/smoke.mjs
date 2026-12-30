import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

const bytes = await readFile(new URL('./blooddb.wasm', import.meta.url));
const module = await WebAssembly.compile(bytes);
assert.deepEqual(WebAssembly.Module.imports(module), []);
const {exports: engine} = await WebAssembly.instantiate(module, {});
engine.__wasm_call_ctors?.();

const handle = engine.blooddb_create();
assert.notEqual(handle, 0n);
assert.equal(engine.blooddb_count(handle), 0n);
assert.equal(engine.blooddb_insert(handle, 42n, 100n, 9n), 1);
assert.equal(engine.blooddb_insert(handle, 42n, 99n, 3n), 0);
assert.equal(engine.blooddb_insert(handle, 7n, 50n, 2n), 1);
assert.equal(engine.blooddb_sum(handle, 5n), 100n);
assert.equal(engine.blooddb_sum(handle, 0n), 150n);

const pointer = engine.blood_alloc(16, 16) >>> 0;
assert.notEqual(pointer, 0);
assert.equal(engine.blooddb_lookup(handle, 42n, pointer, pointer + 8), 1);
const view = new DataView(engine.memory.buffer);
assert.equal(view.getBigUint64(pointer, true), 100n);
assert.equal(view.getBigUint64(pointer + 8, true), 9n);
assert.equal(engine.blooddb_lookup(handle, 99n, pointer, pointer + 8), 0);
assert.equal(engine.blooddb_sum_checked(handle, 0n, pointer), 1);
assert.equal(new DataView(engine.memory.buffer).getBigUint64(pointer, true), 150n);
assert.equal(engine.blooddb_insert(handle, 5n, -1n, 0n), 1);
assert.equal(engine.blooddb_sum_checked(handle, 0n, pointer), 0);
assert.equal(engine.blooddb_count(handle), 3n);
engine.blood_free(pointer, 16);
assert.equal(engine.blooddb_drop(handle), 1);
assert.equal(engine.blooddb_count(handle), -1n);
assert.equal(engine.blooddb_drop(handle), 0);
assert.equal(engine.blooddb_insert(handle, 1n, 2n, 3n), 0);
assert.equal(engine.blooddb_sum(handle, 0n), -1n);

for (let i = 0; i < 500; i++) {
  const temporary = engine.blooddb_create();
  assert.notEqual(temporary, 0n);
  assert.equal(engine.blooddb_insert(temporary, BigInt(i), 1n, 0n), 1);
  assert.equal(engine.blooddb_count(temporary), 1n);
  assert.equal(engine.blooddb_drop(temporary), 1);
  assert.equal(engine.blooddb_count(temporary), -1n);
}
console.log(`WASM smoke test passed (${bytes.byteLength} bytes).`);
