<?php
declare(strict_types=1);
namespace Up4Pay;

use PDO;
use PDOStatement;
use RuntimeException;
use Throwable;

final class Store
{
    private PDO $db;
    private string $scope;
    private string $binding;
    private string $key;
    private int $seq;
    private string $kind;

    public function __construct(string $database, string $scope, string $identity)
    {
        $hex = getenv('UP4PAY_STORAGE_KEY');
        if (!trim($scope) || !$identity || !is_string($hex) || !preg_match('/^[a-f0-9]{64}$/iD', $hex)) {
            throw new RuntimeException('Configuração de armazenamento inválida');
        }
        $this->key = hex2bin($hex);
        $this->scope = hash('sha256', $scope);
        $this->binding = $this->tag('binding', $identity);
        if (str_starts_with($database, 'postgresql://') || str_starts_with($database, 'mysql://')) {
            $u = parse_url($database);
            $pg = $u['scheme'] === 'postgresql';
            $this->kind = $pg ? 'pgsql' : 'mysql';
            $host = $u['host'];
            $port = $u['port'] ?? ($pg ? 5432 : 3306);
            $name = substr($u['path'], 1);
            if (!preg_match('/^[\w.-]+$/D', $host) || !preg_match('/^[\w-]+$/D', $name)) {
                throw new RuntimeException('Servidor ou base inválida');
            }
            $dsn = "{$this->kind}:host=$host;port=$port;dbname=$name";
            $options = [PDO::ATTR_EMULATE_PREPARES => false];
            if (!in_array($host, ['localhost','127.0.0.1'], true)) {
                if ($pg) {
                    $dsn .= ';sslmode=verify-full';
                } else {
                    $ca = getenv('UP4PAY_DB_CA') ?: throw new RuntimeException('Defina UP4PAY_DB_CA');
                    $options[PDO::MYSQL_ATTR_SSL_CA] = $ca;
                    $options[PDO::MYSQL_ATTR_SSL_VERIFY_SERVER_CERT] = true;
                }
            }
            $this->db = new PDO($dsn, rawurldecode($u['user']), rawurldecode($u['pass']), $options);
            $legacy = $pg ? "SELECT to_regclass('up4pay_charges') AS old_table"
                : "SELECT table_name AS old_table FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='up4pay_charges'";
        } else {
            if (!str_starts_with($database, '/') && !preg_match('~^[A-Za-z]:[\\\\/]~', $database)) {
                throw new RuntimeException('Use um caminho absoluto para SQLite');
            }
            $this->kind = 'sqlite';
            $this->db = new PDO('sqlite:' . $database);
            $this->db->exec('PRAGMA busy_timeout=10000');
            $legacy = "SELECT name AS old_table FROM sqlite_master WHERE name='up4pay_charges'";
        }
        if ($this->query($legacy)->fetchColumn()) {
            throw new RuntimeException('Migre primeiro a base 0.2');
        }
        $ddl = "CREATE TABLE IF NOT EXISTS up4pay_scopes (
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
)";
        foreach (explode(';', $ddl) as $sql) {
            $this->db->exec($sql . ($this->kind === 'mysql' ? ' ENGINE=InnoDB' : ''));
        }
        $mysql = $this->kind === 'mysql';
        foreach ([
            ['up4pay_records_due', 'up4pay_records', 'scope_id,due,token_id'],
            ['up4pay_events_history', 'up4pay_events', 'scope_id,token_id,seq']
        ] as [$name, $table, $columns]) {
            if ($mysql && $this->query('SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=? AND index_name=?', [$table, $name])->fetchColumn()) continue;
            $guard = $mysql ? '' : 'IF NOT EXISTS ';
            try {
                $this->db->exec("CREATE INDEX {$guard}{$name} ON {$table}({$columns})");
            } catch (\PDOException $e) {
                if (!$mysql || ($e->errorInfo[1] ?? null) !== 1061) throw $e;
            }
        }
        if ($this->kind === 'sqlite') {
            $this->db->exec("CREATE TRIGGER IF NOT EXISTS up4pay_history_update BEFORE UPDATE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;
CREATE TRIGGER IF NOT EXISTS up4pay_history_delete BEFORE DELETE ON up4pay_events BEGIN SELECT RAISE(ABORT, 'append only'); END;");
        }
        $suffix = $this->kind === 'mysql' ? ' ON DUPLICATE KEY UPDATE seq=seq' : ' ON CONFLICT DO NOTHING';
        $this->query('INSERT INTO up4pay_scopes(scope_id,binding) VALUES (?,?)' . $suffix, [$this->scope, $this->binding]);
        $this->atomic(fn() => null);
    }

    private function query(string $sql, array $args = []): PDOStatement
    {
        $stmt = $this->db->prepare($sql);
        $stmt->execute($args);
        return $stmt;
    }

    public function tag(string $purpose, string $value): string
    {
        return hash_hmac('sha256', "$this->scope:$purpose:$value", $this->key);
    }

    private function seal(string $label, array $row): string
    {
        $iv = random_bytes(12);
        $cipher = openssl_encrypt(json_encode($row, JSON_THROW_ON_ERROR), 'aes-256-gcm',
            $this->key, OPENSSL_RAW_DATA, $iv, $tag, $this->scope . $label);
        if ($cipher === false) throw new RuntimeException('Erro de cifra');
        return base64_encode($iv . $cipher . $tag);
    }

    private function open(string $label, string $payload): array
    {
        $raw = base64_decode($payload, true);
        if ($raw === false || strlen($raw) < 28) throw new RuntimeException('Dados inválidos');
        $plain = openssl_decrypt(substr($raw, 12, -16), 'aes-256-gcm', $this->key, OPENSSL_RAW_DATA,
            substr($raw, 0, 12), substr($raw, -16), $this->scope . $label);
        if ($plain === false) throw new RuntimeException('Falha de autenticação');
        return json_decode($plain, true, 512, JSON_THROW_ON_ERROR);
    }

    public function atomic(callable $fn): mixed
    {
        $this->db->exec($this->kind === 'sqlite' ? 'BEGIN IMMEDIATE' : 'BEGIN');
        try {
            $lock = $this->kind === 'sqlite' ? '' : ' FOR UPDATE';
            $row = $this->query('SELECT binding,seq FROM up4pay_scopes WHERE scope_id=?' . $lock, [$this->scope])->fetch(PDO::FETCH_ASSOC);
            if ($row['binding'] !== $this->binding) throw new RuntimeException('Chave, ambiente ou comerciante divergente');
            $this->seq = (int)$row['seq'];
            $result = $fn();
            $this->db->exec('COMMIT');
            return $result;
        } catch (Throwable $e) {
            $this->db->exec('ROLLBACK');
            throw $e;
        }
    }

    public function load(string $token): ?array
    {
        $value = $this->query('SELECT payload FROM up4pay_records WHERE scope_id=? AND token_id=?', [$this->scope, $token])->fetchColumn();
        return $value === false ? null : $this->open($token, $value);
    }

    public function save(array $row, string $kind, bool $insert = false, bool $emit = false): void
    {
        $token = $this->tag('key', $row['idem']);
        $order = in_array($row['status'], ['pending','confirmed'], true) ? $this->tag('order', $row['merchant_ref']) : null;
        $remote = $row['provider_ref'] !== null ? $this->tag('remote', $row['provider_ref']) : null;
        if ($this->query('SELECT token_id FROM up4pay_records WHERE scope_id=? AND (order_id=? OR remote_id=?) AND token_id<>?', [$this->scope, $order, $remote, $token])->fetchColumn()) {
            throw new RuntimeException('Referência já utilizada');
        }
        $values = [$order, $remote, $this->seal($token, $row), $row['due']];
        if ($insert) {
            $this->query('INSERT INTO up4pay_records(scope_id,token_id,order_id,remote_id,payload,due) VALUES (?,?,?,?,?,?)', [$this->scope, $token, ...$values]);
        } else {
            $this->query('UPDATE up4pay_records SET order_id=?,remote_id=?,payload=?,due=? WHERE scope_id=? AND token_id=?', [...$values, $this->scope, $token]);
        }
        $seq = ++$this->seq;
        $this->query('UPDATE up4pay_scopes SET seq=? WHERE scope_id=?', [$seq, $this->scope]);
        $this->query('INSERT INTO up4pay_events(scope_id,seq,token_id,kind,stamped) VALUES (?,?,?,?,?)', [$this->scope, $seq, $token, $kind, time()]);
        if ($emit) {
            $event = array_intersect_key($row, array_flip(['idem','merchant_ref','provider_ref','status','phase','amount']));
            if ($row['phase'] === 'MANUAL_REVIEW') $event['status'] = 'pending';
            $event['id'] = $this->scope . ':' . $seq;
            $this->query('INSERT INTO up4pay_outbox(scope_id,seq,payload) VALUES (?,?,?)', [$this->scope, $seq, $this->seal('event:' . $seq, $event)]);
        }
    }

    public function history(string $key): array
    {
        return $this->query('SELECT seq,kind,stamped FROM up4pay_events WHERE scope_id=? AND token_id=? ORDER BY seq', [$this->scope, $this->tag('key', $key)])->fetchAll(PDO::FETCH_ASSOC);
    }

    public function nextEvent(): ?array
    {
        $row = $this->query('SELECT seq,payload FROM up4pay_outbox WHERE scope_id=? ORDER BY seq LIMIT 1', [$this->scope])->fetch(PDO::FETCH_ASSOC);
        return $row ? $this->open('event:' . $row['seq'], $row['payload']) : null;
    }

    public function ack(string $id): bool
    {
        if (($this->nextEvent()['id'] ?? null) !== $id) return false;
        $this->query('DELETE FROM up4pay_outbox WHERE scope_id=? AND seq=?', [$this->scope, explode(':', $id)[1]]);
        return true;
    }

    public function due(int $now, int $limit): array
    {
        return $this->query('SELECT token_id FROM up4pay_records WHERE scope_id=? AND due>0 AND due<=? ORDER BY due, token_id LIMIT ' . $limit, [$this->scope, $now])->fetchAll(PDO::FETCH_COLUMN);
    }
}
