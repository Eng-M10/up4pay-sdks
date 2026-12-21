import { Store } from './store.js';
import { createHash, randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { ChargeRejected, Up4PayError, prepareCharge } from './index.js';

function normalize(value) {
  if (Array.isArray(value)) return value.map(normalize);
  if (value && typeof value === 'object')
    return Object.fromEntries(Object.keys(value).sort().map(k => [k, normalize(value[k])]));
  return value;
}

function money(value) {
  if (typeof value !== 'string' || !/^\d{1,10}(\.\d{1,2})?$/.test(value)) return null;
  const [whole, fraction = ''] = value.split('.');
  return BigInt(whole).toString() + '.' + fraction.padEnd(2, '0');
}

const now = () => Math.floor(Date.now()/1000);
const validRef = ref => typeof ref === 'string' && /^[a-zA-Z0-9._-]+$/.test(ref)
  && !['.', '..', 'por-esclarecer'].includes(ref);

export class Payments {
  #client;
  #window;
  #store;
  #ready;

  constructor(client, database, scope) {
    const window = process.env.UP4PAY_REVERSAL_WINDOW_SECONDS ?? '86400';
    if (!/^[0-9]{1,9}$/.test(window)) throw new TypeError('Janela de reversão inválida');
    this.#window = Number(window);
    this.#client = client;
    this.#store = new Store(scope, client.storageIdentity);
    this.#ready = this.#store.connect(database);
  }

  async close() { await this.#ready; await this.#store.close(); }
  async find(key) { await this.#ready; return this.#store.atomic(() => this.#store.load(this.#store.tag('key', key))); }
  async history(key) { await this.#ready; return this.#store.atomic(() => this.#store.history(key)); }
  async nextEvent() { await this.#ready; return this.#store.atomic(() => this.#store.nextEvent()); }
  async ack(id) { await this.#ready; return this.#store.atomic(() => this.#store.ack(id)); }

  async redactPhone(key, before) {
    await this.#ready;
    return this.#store.atomic(async () => {
      const row = await this.#store.load(this.#store.tag('key', key));
      if (!row?.phone || !['failed', 'reversed'].includes(row.status) ||
          !Number.isSafeInteger(before) || row.created >= before) return false;
      row.phone = null;
      await this.#store.save(row, 'PHONE_REDACTED');
      return true;
    });
  }

  async createCharge(input) {
    const data = JSON.parse(JSON.stringify(prepareCharge(input)));
    if (!data.referencia.trim()) throw new TypeError('Referência comercial obrigatória');
    data.valor = money(data.valor);
    const key = data.idempotency_key;
    await this.#ready;
    const digest = createHash('sha256').update(JSON.stringify(normalize(data))).digest('hex');
    const [row, send] = await this.#store.atomic(async () => {
      const existing = await this.#store.load(this.#store.tag('key', key));
      if (existing) {
        if (existing.fingerprint !== digest) throw new Error('Chave divergente');
        return [existing, false];
      }
      const record = { idem: key, fingerprint: digest, merchant_ref: data.referencia, amount: data.valor,
        phone: data.msisdn, channel: data.canal ?? null, provider_ref: null, created: now(),
        state: 'AMBIGUO', status: 'pending', phase: 'RESERVED', due: now()+120, attempts: 0, lease: randomUUID() };
      await this.#store.save(record, 'RESERVED', true);
      record.phase = 'DISPATCHING';
      await this.#store.save(record, record.phase);
      return [record, true];
    });
    return send ? this.#send(row, () => this.#client.createCharge(data), true) : row;
  }

  #matches(row, data) {
    return validRef(data.referencia) && (!row.provider_ref || row.provider_ref === data.referencia)
      && data.moeda === 'MZN' && money(data.valor) === row.amount && data.msisdn === row.phone
      && (!row.channel || row.channel === data.canal) && row.merchant_ref === data.referencia_do_cliente;
  }

  async #send(attempt, call, post = false) {
    let data, rejected = false;
    try { data = await call(); }
    catch (error) {
      if (!(error instanceof Up4PayError)) throw error;
      rejected = post && error instanceof ChargeRejected;
    }
    return this.#store.atomic(async () => {
      const row = await this.#store.load(this.#store.tag('key', attempt.idem));
      if (!attempt.lease || row.lease !== attempt.lease) return row;
      row.lease = null;
      const old = row.status;
      let manual = false, nextCheck = 0;
      const clock = now();
      if (rejected) {
        row.state = 'FALHADO';
        row.status = 'failed';
      } else if (data && this.#matches(attempt, data)) {
        row.provider_ref = data.referencia;
        const states = new Map([['CRIADO','pending'], ['PENDENTE','pending'], ['AMBIGUO','pending'],
          ['CONFIRMADO','confirmed'], ['EXPIRADO','failed'], ['FALHADO','failed'], ['REVERTIDO','reversed']]);
        const info = data.confirmacao === undefined ? {} : data.confirmacao;
        manual = !info || typeof info !== 'object' || Array.isArray(info)
          || ('verificacao_manual' in info && info.verificacao_manual !== false)
          || ('confirmada' in info && info.confirmada !== (data.estado === 'CONFIRMADO'))
          || (data.estado === 'CONFIRMADO' && 'pede_atencao' in data && data.pede_atencao !== false);
        const date = info?.proxima_consulta_em;
        if (typeof date === 'string' && /T.*(Z|[+-]\d\d:\d\d)$/.test(date))
          nextCheck = Math.ceil(Date.parse(date) / 1000) || 0;
        const state = !manual && states.has(data.estado) ? data.estado : 'AMBIGUO';
        if (old === 'pending' || (old === 'confirmed' && state === 'REVERTIDO')) {
          row.state = state;
          row.status = states.get(state);
        }
      }
      if (manual) {
        row.phase = 'MANUAL_REVIEW';
        row.due = 0;
      } else if (row.status === 'confirmed') {
        row.watch_until ??= clock + this.#window;
        row.phase = 'CONFIRMED';
        row.due = clock < row.watch_until && nextCheck <= row.watch_until ? Math.max(nextCheck, Math.min(clock + 3600, row.watch_until)) : 0;
      } else if (row.status !== 'pending') {
        row.phase = row.status.toUpperCase();
        row.due = 0;
      } else if (!row.provider_ref || row.attempts >= 20) {
        row.phase = 'MANUAL_REVIEW';
        row.due = 0;
      } else {
        row.phase = row.state === 'AMBIGUO' ? 'AMBIGUOUS' : 'PENDING';
        row.due = nextCheck > clock ? nextCheck : clock + Math.min(3600, 30 * 2 ** row.attempts);
      }
      const review = row.phase === 'MANUAL_REVIEW';
      const emit = old !== row.status || (review && !row.review_alerted);
      row.review_alerted = review;
      await this.#store.save(row, row.phase, false, emit);
      return row;
    });
  }

  async refresh(key, verifiedReference) {
    await this.#ready;
    return this.#claim(this.#store.tag('key', key), verifiedReference, false);
  }

  async #claim(token, reference, automatic) {
    const [row, ref] = await this.#store.atomic(async () => {
      const record = await this.#store.load(token);
      if (!record) throw new Error('Cobrança inexistente');
      if (automatic && (!record.due || record.due > now())) return [null];
      if (['failed','reversed'].includes(record.status) || (record.lease && record.due > now())) return [record];
      const target = record.provider_ref || reference;
      if (!target) {
        if (record.phase !== 'MANUAL_REVIEW') {
          Object.assign(record, { phase: 'MANUAL_REVIEW', lease: null, due: 0, review_alerted: true });
          await this.#store.save(record, record.phase, false, true);
        }
        return [record];
      }
      if (!validRef(target)) throw new TypeError('Referência inválida');
      Object.assign(record, { lease: randomUUID(), attempts: record.attempts+1, due: now()+120, phase: 'RECONCILING' });
      await this.#store.save(record, record.phase);
      record.provider_ref = target;
      return [record, target];
    });
    return ref ? this.#send(row, () => this.#client.getCharge(ref)) : row;
  }

  async reconcile(limit = 100) {
    if (!Number.isInteger(limit) || limit < 1 || limit > 200) throw new TypeError('Limite inválido');
    await this.#ready;
    const tokens = await this.#store.atomic(() => this.#store.due(now(), limit));
    const results = [];
    for (const { token_id } of tokens) {
      const row = await this.#claim(token_id, null, true);
      if (row) results.push(row);
    }
    return results;
  }

  async run(interval = 60, signal) {
    if (!Number.isInteger(interval) || interval < 1 || interval > 2147483) throw new TypeError('Intervalo inválido');
    while (!signal?.aborted) {
      await this.reconcile();
      try { await delay(interval * 1000, undefined, { signal }); }
      catch (error) { if (error.name !== 'AbortError') throw error; }
    }
  }
}
