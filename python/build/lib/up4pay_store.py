"""Short serialised transactions per application. No network calls inside the lock."""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


SCHEMA = """CREATE TABLE IF NOT EXISTS up4pay_scopes (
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
)"""


class Store:
    def __init__(self, database, scope, identity, *, storage_key=None):
        key = bytes.fromhex(storage_key if storage_key is not None else os.environ["UP4PAY_STORAGE_KEY"])
        if len(key) != 32 or not scope.strip() or not identity:
            raise ValueError("Configuração de armazenamento inválida")
        self.cipher = AESGCM(key)
        self.scope = hashlib.sha256(scope.encode()).hexdigest()
        self.key = key
        self.binding = self.tag("binding", identity)
        db = str(database)
        if db.startswith("postgresql://"):
            import psycopg
            from psycopg.rows import dict_row
            from urllib.parse import urlsplit
            opts = {} if urlsplit(db).hostname in ("localhost", "127.0.0.1", "::1") else {"sslmode": "verify-full"}
            self.conn = psycopg.connect(db, autocommit=True, row_factory=dict_row, **opts)
            self.kind = "pg"
            legacy = "SELECT to_regclass('up4pay_charges') AS old_table"
        elif db.startswith("mysql://"):
            import pymysql
            from urllib.parse import unquote, urlsplit
            u = urlsplit(db)
            if u.hostname not in ("localhost", "127.0.0.1", "::1") and not os.getenv("UP4PAY_DB_CA"):
                raise ValueError("Defina UP4PAY_DB_CA para MySQL remoto")
            self.conn = pymysql.connect(host=u.hostname, port=u.port or 3306, user=unquote(u.username),
                password=unquote(u.password), database=u.path[1:], autocommit=True,
                ssl_ca=os.getenv("UP4PAY_DB_CA"), ssl_verify_identity=bool(os.getenv("UP4PAY_DB_CA")),
                cursorclass=pymysql.cursors.DictCursor)
            self.kind = "mysql"
            legacy = "SELECT table_name AS old_table FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='up4pay_charges'"
        else:
            if not Path(db).is_absolute():
                raise ValueError("Use um caminho absoluto para SQLite")
            self.conn = sqlite3.connect(db, timeout=10, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.kind = "sqlite"
            legacy = "SELECT name AS old_table FROM sqlite_master WHERE name='up4pay_charges'"
        old = self.one(legacy)
        if old and old["old_table"]:
            self.conn.close()
            raise ValueError("Migre primeiro a base 0.2")
        for statement in SCHEMA.split(";"):
            self.query(statement + (" ENGINE=InnoDB" if self.kind == "mysql" else ""))
        for name, table, columns in (
            ("up4pay_records_due", "up4pay_records", "scope_id,due,token_id"),
            ("up4pay_events_history", "up4pay_events", "scope_id,token_id,seq"),
        ):
            if self.kind == "mysql" and self.one("SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=? AND index_name=?", (table, name)):
                continue
            guard = "" if self.kind == "mysql" else "IF NOT EXISTS "
            try:
                self.query(f"CREATE INDEX {guard}{name} ON {table}({columns})")
            except Exception as exc:
                if self.kind != "mysql" or exc.args[:1] != (1061,):
                    raise
        if self.kind == "sqlite":
            self.conn.executescript("""CREATE TRIGGER IF NOT EXISTS up4pay_history_update BEFORE UPDATE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS up4pay_history_delete BEFORE DELETE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;""")
        suffix = " ON DUPLICATE KEY UPDATE seq=seq" if self.kind == "mysql" else " ON CONFLICT DO NOTHING"
        self.query("INSERT INTO up4pay_scopes(scope_id,binding) VALUES (?,?)" + suffix, (self.scope, self.binding))
        try:
            with self.atomic():
                pass
        except BaseException:
            self.conn.close()
            raise

    def query(self, sql, args=()):
        cur = self.conn.cursor()
        cur.execute(sql if self.kind == "sqlite" else sql.replace("?", "%s"), args)
        return cur

    def one(self, sql, args=()):
        return self.query(sql, args).fetchone()

    def tag(self, purpose, value):
        return hmac.new(self.key, f"{self.scope}:{purpose}:{value}".encode(), "sha256").hexdigest()

    def seal(self, label, row):
        iv = os.urandom(12)
        data = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode()
        return base64.b64encode(iv + self.cipher.encrypt(iv, data, (self.scope + label).encode())).decode()

    def open(self, label, payload):
        raw = base64.b64decode(payload)
        return json.loads(self.cipher.decrypt(raw[:12], raw[12:], (self.scope + label).encode()))

    @contextmanager
    def atomic(self):
        self.query("BEGIN IMMEDIATE" if self.kind == "sqlite" else "BEGIN")
        try:
            lock = "" if self.kind == "sqlite" else " FOR UPDATE"
            row = self.one("SELECT binding,seq FROM up4pay_scopes WHERE scope_id=?" + lock, (self.scope,))
            if row["binding"] != self.binding:
                raise ValueError("Chave, ambiente ou comerciante divergente")
            self.seq = int(row["seq"])
            yield
            self.query("COMMIT")
        except BaseException:
            self.query("ROLLBACK")
            raise

    def load(self, token):
        row = self.one("SELECT payload FROM up4pay_records WHERE scope_id=? AND token_id=?", (self.scope, token))
        return self.open(token, row["payload"]) if row else None

    def save(self, row, kind, *, new=False, emit=False):
        token = self.tag("key", row["idem"])
        order = self.tag("order", row["merchant_ref"]) if row["status"] in ("pending", "confirmed") else None
        remote = self.tag("remote", row["provider_ref"]) if row["provider_ref"] else None
        ids = (self.scope, token)
        if self.one("SELECT token_id FROM up4pay_records WHERE scope_id=? AND (order_id=? OR remote_id=?) AND token_id<>?", (self.scope, order, remote, token)):
            raise ValueError("Referência já utilizada")
        values = (order, remote, self.seal(token, row), row["due"])
        if new:
            self.query("INSERT INTO up4pay_records(scope_id,token_id,order_id,remote_id,payload,due) VALUES (?,?,?,?,?,?)", ids + values)
        else:
            self.query("UPDATE up4pay_records SET order_id=?,remote_id=?,payload=?,due=? WHERE scope_id=? AND token_id=?", values + ids)
        self.seq += 1
        self.query("UPDATE up4pay_scopes SET seq=? WHERE scope_id=?", (self.seq, self.scope))
        self.query("INSERT INTO up4pay_events(scope_id,seq,token_id,kind,stamped) VALUES (?,?,?,?,?)", (self.scope, self.seq, token, kind, int(time.time())))
        if emit:
            event = {k: row[k] for k in ("idem", "merchant_ref", "provider_ref", "status", "phase", "amount")}
            if row["phase"] == "MANUAL_REVIEW":
                event["status"] = "pending"
            event["id"] = self.scope + ":" + str(self.seq)
            self.query("INSERT INTO up4pay_outbox(scope_id,seq,payload) VALUES (?,?,?)", (self.scope, self.seq, self.seal("event:" + str(self.seq), event)))

    def history(self, key):
        return [dict(r) for r in self.query("SELECT seq,kind,stamped FROM up4pay_events WHERE scope_id=? AND token_id=? ORDER BY seq", (self.scope, self.tag("key", key))).fetchall()]

    def next_event(self):
        row = self.one("SELECT seq,payload FROM up4pay_outbox WHERE scope_id=? ORDER BY seq LIMIT 1", (self.scope,))
        return self.open("event:" + str(row["seq"]), row["payload"]) if row else None

    def ack(self, event_id):
        with self.atomic():
            event = self.next_event()
            if not event or event["id"] != event_id:
                return False
            self.query("DELETE FROM up4pay_outbox WHERE scope_id=? AND seq=?", (self.scope, int(event_id.split(":")[1])))
            return True

    def due(self, now, limit):
        return [r["token_id"] for r in self.query("SELECT token_id FROM up4pay_records WHERE scope_id=? AND due>0 AND due<=? ORDER BY due, token_id LIMIT " + str(int(limit)), (self.scope, now)).fetchall()]
