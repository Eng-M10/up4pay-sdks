import { createCipheriv, createDecipheriv, createHash, createHmac, randomBytes } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { isAbsolute } from 'node:path';
import { readFileSync } from 'node:fs';

const schema = `CREATE TABLE IF NOT EXISTS up4pay_scopes (
 scope_id CHAR(64) PRIMARY KEY, binding CHAR(64) NOT NULL, seq BIGINT NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS up4pay_records (
 scope_id CHAR(64) NOT NULL, token_id CHAR(64) NOT NULL, order_id CHAR(64), remote_id CHAR(64),
 payload TEXT NOT NULL, due BIGINT NOT NULL, PRIMARY KEY(scope_id,token_id),
 UNIQUE(scope_id,order_id), UNIQUE(scope_id,remote_id)
);
CREATE TABLE IF NOT EXISTS up4pay_events (
 scope_id CHAR(64) NOT NULL, seq BIGINT NOT NULL, token_id CHAR(64) NOT NULL,
 kind VARCHAR(32) NOT NULL, stamped BIGINT NOT NULL, PRIMARY KEY(scope_id,seq)
);
CREATE TABLE IF NOT EXISTS up4pay_outbox (
 scope_id CHAR(64) NOT NULL, seq BIGINT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(scope_id,seq)
)`;

let sqliteQueue = Promise.resolve();

export class Store {
  #key;
  #binding;
  #db;
  #kind;
  #seq;
  #queue = Promise.resolve();

  constructor(scope, identity) {
    if (!scope.trim() || !identity || !/^[a-f0-9]{64}$/i.test(process.env.UP4PAY_STORAGE_KEY ?? ''))
      throw new TypeError('Configuração de armazenamento inválida');
    this.#key = Buffer.from(process.env.UP4PAY_STORAGE_KEY, 'hex');
    this.scope = createHash('sha256').update(scope).digest('hex');
    this.#binding = this.tag('binding', identity);
  }

  async connect(database) {
    let legacy;
    if (database.startsWith('postgresql://')) {
      const { default: pg } = await import('pg');
      this.#kind = 'pg';
      const u = new URL(database);
      if (!['localhost','127.0.0.1','[::1]'].includes(u.hostname)) {
        if (u.search) throw new Error('Use UP4PAY_DB_CA para PostgreSQL remoto');
        const ca = process.env.UP4PAY_DB_CA;
        this.#db = new pg.Client({ connectionString: database, ssl: { rejectUnauthorized: true,
          ...(ca && { ca: readFileSync(ca) }) } });
      } else this.#db = new pg.Client({ connectionString: database });
      await this.#db.connect();
      legacy = "SELECT to_regclass('up4pay_charges') AS old_table";
    } else if (database.startsWith('mysql://')) {
      const mysql = await import('mysql2/promise');
      const u = new URL(database);
      const ca = process.env.UP4PAY_DB_CA;
      if (!['localhost','127.0.0.1','[::1]'].includes(u.hostname) && !ca)
        throw new Error('Defina UP4PAY_DB_CA para MySQL remoto');
      this.#kind = 'mysql';
      this.#db = await mysql.createConnection({ host: u.hostname, port: Number(u.port || 3306),
        user: decodeURIComponent(u.username), password: decodeURIComponent(u.password),
        database: u.pathname.slice(1), ssl: ca ? { ca: readFileSync(ca), rejectUnauthorized: true } : undefined });
      legacy = "SELECT table_name AS old_table FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='up4pay_charges'";
    } else {
      if (!isAbsolute(database)) throw new TypeError('Use um caminho absoluto para SQLite');
      this.#kind = 'sqlite';
      this.#db = new DatabaseSync(database);
      this.#db.exec('PRAGMA busy_timeout=10000');
      legacy = "SELECT name AS old_table FROM sqlite_master WHERE name='up4pay_charges'";
    }
    try {
      if ((await this.#query(legacy))[0]?.old_table) throw new Error('Migre primeiro a base 0.2');
      for (const ddl of schema.split(';'))
        await this.#query(ddl + (this.#kind === 'mysql' ? ' ENGINE=InnoDB' : ''));
      const mysql = this.#kind === 'mysql';
      for (const [name, table, columns] of [
        ['up4pay_records_due', 'up4pay_records', 'scope_id,due,token_id'],
        ['up4pay_events_history', 'up4pay_events', 'scope_id,token_id,seq']
      ]) {
        if (mysql && (await this.#query('SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=? AND index_name=?', [table, name])).length) continue;
        try {
          await this.#query(`CREATE INDEX ${mysql ? '' : 'IF NOT EXISTS '}${name} ON ${table}(${columns})`);
        } catch (error) {
          if (!mysql || error.errno !== 1061) throw error;
        }
      }
      if (this.#kind === 'sqlite') this.#db.exec(`CREATE TRIGGER IF NOT EXISTS up4pay_history_update BEFORE UPDATE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS up4pay_history_delete BEFORE DELETE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;`);
      const suffix = this.#kind === 'mysql' ? ' ON DUPLICATE KEY UPDATE seq=seq' : ' ON CONFLICT DO NOTHING';
      await this.#query('INSERT INTO up4pay_scopes(scope_id,binding) VALUES (?,?)' + suffix, [this.scope, this.#binding]);
      await this.atomic(() => {});
    } catch (err) {
      await this.close();
      throw err;
    }
  }

  close() { return this.#kind === 'sqlite' ? this.#db.close() : this.#db.end(); }

  async #query(sql, args = []) {
    if (this.#kind === 'pg') {
      let index = 0;
      return (await this.#db.query(sql.replace(/\?/g, () => '$' + (++index)), args)).rows;
    }
    if (this.#kind === 'mysql') return (await this.#db.query(sql, args))[0];
    return this.#db.prepare(sql).all(...args);
  }

  tag(purpose, value) {
    return createHmac('sha256', this.#key).update(this.scope + ':' + purpose + ':' + value).digest('hex');
  }

  #seal(label, row) {
    const iv = randomBytes(12);
    const c = createCipheriv('aes-256-gcm', this.#key, iv);
    c.setAAD(Buffer.from(this.scope + label));
    return Buffer.concat([iv, c.update(JSON.stringify(row)), c.final(), c.getAuthTag()]).toString('base64');
  }

  #open(label, payload) {
    const data = Buffer.from(payload, 'base64');
    const c = createDecipheriv('aes-256-gcm', this.#key, data.subarray(0, 12));
    c.setAAD(Buffer.from(this.scope + label));
    c.setAuthTag(data.subarray(-16));
    return JSON.parse(Buffer.concat([c.update(data.subarray(12, -16)), c.final()]).toString());
  }

  atomic(fn) {
    const queue = this.#kind === 'sqlite' ? sqliteQueue : this.#queue;
    const task = queue.then(async () => {
      await this.#query(this.#kind === 'sqlite' ? 'BEGIN IMMEDIATE' : 'BEGIN');
      try {
        const [row] = await this.#query('SELECT binding,seq FROM up4pay_scopes WHERE scope_id=?' + (this.#kind === 'sqlite' ? '' : ' FOR UPDATE'), [this.scope]);
        if (row.binding !== this.#binding) throw new Error('Chave, ambiente ou comerciante divergente');
        this.#seq = Number(row.seq);
        const result = await fn();
        await this.#query('COMMIT');
        return result;
      } catch (e) {
        await this.#query('ROLLBACK');
        throw e;
      }
    });
    this.#queue = task.catch(() => {});
    if (this.#kind === 'sqlite') sqliteQueue = this.#queue;
    return task;
  }

  async load(token) {
    const [row] = await this.#query('SELECT payload FROM up4pay_records WHERE scope_id=? AND token_id=?', [this.scope, token]);
    return row ? this.#open(token, row.payload) : null;
  }

  async save(row, kind, insert = false, emit = false) {
    const token = this.tag('key', row.idem);
    const order = ['pending','confirmed'].includes(row.status) ? this.tag('order', row.merchant_ref) : null;
    const remote = row.provider_ref ? this.tag('remote', row.provider_ref) : null;
    if ((await this.#query('SELECT token_id FROM up4pay_records WHERE scope_id=? AND (order_id=? OR remote_id=?) AND token_id<>?', [this.scope, order, remote, token])).length)
      throw new Error('Referência já utilizada');
    const values = [order, remote, this.#seal(token, row), row.due];
    if (insert) await this.#query('INSERT INTO up4pay_records(scope_id,token_id,order_id,remote_id,payload,due) VALUES (?,?,?,?,?,?)', [this.scope, token, ...values]);
    else await this.#query('UPDATE up4pay_records SET order_id=?,remote_id=?,payload=?,due=? WHERE scope_id=? AND token_id=?', [...values, this.scope, token]);
    const seq = ++this.#seq;
    await this.#query('UPDATE up4pay_scopes SET seq=? WHERE scope_id=?', [seq, this.scope]);
    await this.#query('INSERT INTO up4pay_events(scope_id,seq,token_id,kind,stamped) VALUES (?,?,?,?,?)', [this.scope, seq, token, kind, Math.floor(Date.now()/1000)]);
    if (emit) {
      const { idem, merchant_ref, provider_ref, status, phase, amount } = row;
      const event = { id: this.scope + ':' + seq, idem, merchant_ref, provider_ref, status, phase, amount };
      if (phase === 'MANUAL_REVIEW') event.status = 'pending';
      await this.#query('INSERT INTO up4pay_outbox(scope_id,seq,payload) VALUES (?,?,?)', [this.scope, seq, this.#seal('event:' + seq, event)]);
    }
  }

  history(key) { return this.#query('SELECT seq,kind,stamped FROM up4pay_events WHERE scope_id=? AND token_id=? ORDER BY seq', [this.scope, this.tag('key', key)]); }

  async nextEvent() {
    const [row] = await this.#query('SELECT seq,payload FROM up4pay_outbox WHERE scope_id=? ORDER BY seq LIMIT 1', [this.scope]);
    return row ? this.#open('event:' + row.seq, row.payload) : null;
  }

  async ack(id) {
    const event = await this.nextEvent();
    if (!event || event.id !== id) return false;
    await this.#query('DELETE FROM up4pay_outbox WHERE scope_id=? AND seq=?', [this.scope, id.split(':')[1]]);
    return true;
  }

  due(now, limit) { return this.#query('SELECT token_id FROM up4pay_records WHERE scope_id=? AND due>0 AND due<=? ORDER BY due, token_id LIMIT ' + limit, [this.scope, now]); }
}
