import { createHash } from 'node:crypto';
export class Up4PayError extends Error {
  constructor(status) {
    super(status ? 'Up4Pay HTTP ' + status : 'Resposta inconclusiva');
    this.status = status;
  }
}

export class ChargeRejected extends Up4PayError {}

export class Up4Pay {
  #token;
  #url;

  constructor(token, baseUrl = 'https://up4pay-test.updigital.co.mz/api/v1') {
    const url = new URL(baseUrl);
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash)
      throw new TypeError('URL HTTPS inválido');
    this.#url = url.href.replace(/\/+$/, '');
    this.#token = token.trim().replace(/^Bearer +/i, '');
    if (!this.#token || /\s/.test(this.#token)) throw new TypeError('Token inválido');
  }

  get storageIdentity() {
    const id = this.#token.includes(':') ? this.#token.split(':')[0] : createHash('sha256').update(this.#token).digest('hex');
    return this.#url + '|' + id;
  }

  async #request(path, data) {
    const body = JSON.stringify(data);
    try {
      const response = await fetch(this.#url + path, {
        method: data ? 'POST' : 'GET', body, redirect: 'manual',
        signal: AbortSignal.timeout(30000),
        headers: { Authorization: 'Bearer ' + this.#token, Accept: 'application/json',
          ...(data && { 'Content-Type': 'application/json' }) }
      });
      if (data && response.status === 400) {
        const details = await response.json();
        if (details?.erro?.codigo === 'recusado') throw new ChargeRejected(400);
      }
      if (!response.ok) throw new Up4PayError(response.status);
      const result = await response.json();
      const list = path.startsWith('/cobrancas/?') || path === '/cobrancas/por-esclarecer/';
      if (list && Array.isArray(result?.resultados)) return result.resultados;
      if (!result || typeof result !== 'object' || list !== Array.isArray(result))
        throw new Up4PayError();
      if (path === '/metodos/' && !Array.isArray(result.metodos)) throw new Up4PayError();
      if (!list && path.startsWith('/cobrancas/') && (!data || 'ambiente' in result)) {
        const env = new URL(this.#url).hostname === 'up4pay-test.updigital.co.mz' ? 'SANDBOX' : 'PRODUCAO';
        if (result.ambiente !== env) throw new Up4PayError();
      }
      return result;
    } catch (error) {
      throw error instanceof Up4PayError ? error : new Up4PayError();
    }
  }

  methods() { return this.#request('/metodos/'); }

  listMethods() { return this.methods(); }

  listCharges({ desde, estado, limite = 50 } = {}) {
    if (!Number.isInteger(limite) || limite < 1 || limite > 200) throw new TypeError('Limite inválido');
    const query = new URLSearchParams({ limite });
    if (desde) query.set('desde', desde);
    if (estado) query.set('estado', estado);
    return this.#request('/cobrancas/?' + query);
  }

  listUnresolvedCharges() { return this.#request('/cobrancas/por-esclarecer/'); }

  getCharge(reference) {
    if (typeof reference !== 'string' || ['.', '..', 'por-esclarecer'].includes(reference) || !/^[a-zA-Z0-9._-]+$/.test(reference))
      throw new TypeError('Referência inválida');
    return this.#request('/cobrancas/' + reference + '/');
  }

  createCharge(data) { return this.#request('/cobrancas/', prepareCharge(data)); }
}

export function prepareCharge({ canal, msisdn, valor, idempotency_key, referencia = '', descricao = 'Pagamento', metadata }) {
    if (metadata !== undefined && (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)))
      throw new TypeError('Metadata inválida');
    if (typeof referencia !== 'string' || typeof descricao !== 'string') throw new TypeError('Dados inválidos');
    const phone = msisdn.replace(/[\s()+-]/g, '').replace(/^258/, '');
    if (![undefined, 'MPESA', 'EMOLA', 'MKESH', 'CARTAO'].includes(canal) || !/^8[2-8][0-9]{7}$/.test(phone))
      throw new TypeError('Canal ou telefone inválido');
    if (typeof valor !== 'string' || !/^\d{1,10}(\.\d{1,2})?$/.test(valor) || !/[1-9]/.test(valor))
      throw new TypeError('Valor inválido');
    if (idempotency_key.length > 128 || !idempotency_key.trim() || referencia.length > 80 || descricao.length > 160)
      throw new TypeError('Dados de cobrança inválidos');
    return { canal, msisdn: phone, valor, idempotency_key, referencia, descricao, metadata };
}
