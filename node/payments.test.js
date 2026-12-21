import { randomBytes, randomUUID } from 'node:crypto';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, unlinkSync, rmdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Payments } from './payments.js';
import { ChargeRejected, Up4PayError } from './index.js';

test('recovery, concurrent reservation, mismatch, reversal and timeout', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'sdk-'));
  const db = process.env.SDK_TEST_DB || join(dir, 'db');
  const scope = randomUUID();
  process.env.UP4PAY_STORAGE_KEY ??= randomBytes(32).toString('hex');
  const data = { msisdn: '840000001', valor: '1', referencia: 'order', idempotency_key: 'k' };
  const result = { referencia: 'p.1', moeda: 'MZN', valor: '1.00', msisdn: data.msisdn,
    referencia_do_cliente: 'order', estado: 'PENDENTE' };
  let calls = 0, current = result;
  const api = { storageIdentity: 'sandbox|test',
    async createCharge() { if (++calls > 1) throw new Up4PayError(); return result; },
    async getCharge() { return current; }
  };
  let p = new Payments(api, db, scope);
  const second = new Payments(api, db, scope);
  await Promise.all([p.createCharge(data), second.createCharge(data)]);
  await p.close();
  await second.close();
  p = new Payments(api, db, scope);
  await p.createCharge(data);
  await assert.rejects(p.createCharge({ ...data, valor: '2' }));
  await assert.rejects(p.createCharge({ ...data, idempotency_key: 'other' }));
  assert.equal(calls, 1);
  const realNow = Date.now;
  const tick = async () => {
    const due = (await p.find('k')).due;
    Date.now = () => (due+1)*1000;
    try { return await p.reconcile(); } finally { Date.now = realNow; }
  };
  assert.deepEqual(await p.reconcile(), []);
  for (const change of [{ valor: '2' }, { referencia: 'other' }, { estado: 'NEW' }]) {
    current = { ...result, estado: 'CONFIRMADO', ...change };
    assert.equal((await tick())[0].status, 'pending');
  }
  current = { ...result, estado: 'CONFIRMADO' };
  assert.equal((await tick())[0].status, 'confirmed');
  assert.deepEqual(await p.reconcile(), []);
  await p.close();
  p = new Payments(api, db, scope);
  const event = await p.nextEvent();
  assert.deepEqual(event, await p.nextEvent());
  assert.equal(event.status, 'confirmed');
  assert.equal(await p.ack('wrong'), false);
  assert.equal(await p.ack(event.id), true);
  assert.equal(await p.ack(event.id), false);
  await assert.rejects(p.createCharge({ ...data, idempotency_key: 'again' }));
  assert.equal((await p.history('k'))[0].kind, 'RESERVED');
  current = result;
  assert.equal((await p.refresh('k')).status, 'confirmed');
  current = { ...result, estado: 'REVERTIDO' };
  assert.equal((await p.refresh('k')).status, 'reversed');
  assert.equal(await p.redactPhone('k', (await p.find('k')).created + 1), true);
  assert.equal((await p.find('k')).phone, null);
  const next = { ...data, idempotency_key: 'new', referencia: 'order2' };
  await p.createCharge(next);
  assert.equal((await p.createCharge(next)).provider_ref, null);
  assert.equal(calls, 2);
  current = { ...result, referencia: 'p2', referencia_do_cliente: 'order2' };
  assert.equal((await p.refresh('new', 'p2')).provider_ref, 'p2');
  await p.close();
  const rejected = new Payments({ storageIdentity: 'sandbox|test', createCharge() { throw new ChargeRejected(400); } }, db, scope);
  assert.equal((await rejected.createCharge({ ...data, idempotency_key: 'bad' })).status, 'failed');
  await rejected.close();
  await assert.rejects(new Payments({ storageIdentity: 'prod|test' }, db, scope).find('k'));
  if (!process.env.SDK_TEST_DB) {
    assert.equal(readFileSync(db).includes('840000001'), false);
    unlinkSync(db);
  }
  rmdirSync(dir);
});

test('shared payment contract', async t => {
  const cases = JSON.parse(readFileSync(new URL('../contracts/payment-cases.json', import.meta.url)));
  const dir = mkdtempSync(join(tmpdir(), 'sdk-'));
  const db = process.env.SDK_TEST_DB || join(dir, 'db');
  process.env.UP4PAY_STORAGE_KEY ??= randomBytes(32).toString('hex');
  const old = process.env.UP4PAY_REVERSAL_WINDOW_SECONDS;
  process.env.UP4PAY_REVERSAL_WINDOW_SECONDS = '90';
  t.after(() => {
    if (old === undefined) delete process.env.UP4PAY_REVERSAL_WINDOW_SECONDS;
    else process.env.UP4PAY_REVERSAL_WINDOW_SECONDS = old;
  });
  let clock;
  t.mock.method(Date, 'now', () => clock * 1000);
  for (const item of cases) {
    clock = 1700000000;
    const base = { referencia:'ref', referencia_do_cliente:'o', moeda:'MZN', valor:'1', msisdn:'840000001' };
    let result = { ...base, ...item.response };
    const api = { storageIdentity:'sandbox|test', createCharge:()=>result, getCharge:()=>result };
    const p = new Payments(api, db, randomUUID());
    const row = await p.createCharge({ referencia:'o', idempotency_key:'k', valor:'1', msisdn:'840000001' });
    for (const field of ['phase','status','due']) assert.equal(row[field], item[field]);
    if (row.phase === 'MANUAL_REVIEW') {
      const event = await p.nextEvent();
      assert.equal(event.phase, 'MANUAL_REVIEW');
      await p.ack(event.id);
      await p.refresh('k');
      assert.equal(await p.nextEvent(), null);
    }
    if (row.status === 'confirmed') {
      await p.ack((await p.nextEvent()).id);
      result = { ...base, estado: 'CONFIRMADO', confirmacao: { confirmada: false } };
      assert.equal((await p.refresh('k')).phase, 'MANUAL_REVIEW');
      const event = await p.nextEvent();
      assert.equal(event.status, 'pending');
      await p.ack(event.id);
      result = { ...base, ...item.response };
      assert.equal((await p.refresh('k')).due, row.due);
      clock = row.due - 1;
      assert.deepEqual(await p.reconcile(), []);
      clock++;
      result = { ...base, estado:'REVERTIDO' };
      assert.equal((await p.reconcile())[0].status, 'reversed');
      assert.deepEqual(await p.reconcile(), []);
    }
    await p.close();
  }
  if (!process.env.SDK_TEST_DB) unlinkSync(db);
  rmdirSync(dir);
});
