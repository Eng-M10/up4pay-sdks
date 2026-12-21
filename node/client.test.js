import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Up4Pay, Up4PayError } from './index.js';

test('cobrança, consulta, métodos e falhas', async t => {
  const api = new Up4Pay('Bearer teste');
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ referencia: 'abc', ambiente: 'SANDBOX' }));
  const input = { canal: 'MPESA', msisdn: '+258840000001', valor: '1.00', idempotency_key: 'abc' };
  const result = await api.createCharge(input);
  const [url, options] = fetch.mock.calls[0].arguments;
  assert.ok(url.endsWith('/api/v1/cobrancas/'));
  assert.equal(options.headers.Authorization, 'Bearer teste');
  assert.equal(options.redirect, 'manual');
  assert.equal(JSON.parse(options.body).msisdn, '840000001');
  assert.equal(JSON.parse(options.body).idempotency_key, 'abc');
  await api.getCharge(result.referencia);
  assert.ok(fetch.mock.calls[1].arguments[0].endsWith('/cobrancas/abc/'));
  assert.equal(fetch.mock.calls[1].arguments[1].body, undefined);
  assert.throws(() => api.createCharge({ ...input, valor: '0.001' }));
  assert.throws(() => api.createCharge({ ...input, idempotency_key: '' }));
  fetch.mock.mockImplementation(async () => Response.json({ ambiente: 'PRODUCAO' }));
  await assert.rejects(api.getCharge('abc'), Up4PayError);
  fetch.mock.mockImplementation(async () => new Response('', { status: 503 }));
  await assert.rejects(api.methods(), { status: 503 });
  fetch.mock.mockImplementation(async () => { throw Error('timeout'); });
  await assert.rejects(api.createCharge(input), Up4PayError);
  assert.equal(fetch.mock.callCount(), 5);
});
