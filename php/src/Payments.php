<?php
declare(strict_types=1);

namespace Up4Pay;

use RuntimeException;
use InvalidArgumentException;
use JsonException;

final class Payments
{
    private Store $store;
    private int $window;

    public function __construct(private Client $client, string $database, string $scope)
    {
        $window = getenv('UP4PAY_REVERSAL_WINDOW_SECONDS');
        if ($window === false) $window = '86400';
        if (!preg_match('/^[0-9]{1,9}$/D', $window)) throw new InvalidArgumentException('Janela de reversão inválida');
        $this->window = (int)$window;
        $this->store = new Store($database, $scope, $client->storageIdentity());
    }

    public function find(string $key): ?array
    {
        return $this->store->load($this->store->tag('key', $key));
    }

    public function history(string $key): array { return $this->store->history($key); }
    public function nextEvent(): ?array { return $this->store->nextEvent(); }
    public function ack(string $id): bool { return $this->store->atomic(fn() => $this->store->ack($id)); }

    private static function canonical(array $values): array
    {
        if (!array_is_list($values)) {
            ksort($values, SORT_STRING);
        }
        foreach ($values as $key => $value) {
            if (is_array($value)) {
                $values[$key] = self::canonical($value);
            }
        }
        return $values;
    }

    private static function amount(mixed $value): ?string
    {
        if (!is_string($value) || !preg_match('/^\d{1,10}(\.\d{1,2})?$/D', $value)) {
            return null;
        }
        $parts = explode('.', $value);
        return (ltrim($parts[0], '0') ?: '0') . '.' . str_pad($parts[1] ?? '', 2, '0');
    }

    public function redactPhone(string $key, int $before): bool
    {
        return $this->store->atomic(function () use ($key, $before) {
            $row = $this->find($key);
            if (!$row || !$row['phone'] || !in_array($row['status'], ['failed','reversed'], true)
                || $row['created'] >= $before) return false;
            $row['phone'] = null;
            $this->store->save($row, 'PHONE_REDACTED');
            return true;
        });
    }

    public function createCharge(array $input): array
    {
        $data = Client::prepareCharge($input);
        $data['valor'] = self::amount($data['valor']);
        $key = $data['idempotency_key'];
        if (trim($data['referencia']) === '') throw new InvalidArgumentException('Referência comercial obrigatória');
        $digest = hash('sha256', json_encode(self::canonical($data), JSON_THROW_ON_ERROR));
        [$row, $send] = $this->store->atomic(function () use ($key, $digest, $data) {
            $row = $this->find($key);
            if ($row) {
                if ($row['fingerprint'] !== $digest) throw new InvalidArgumentException('Chave divergente');
                return [$row, false];
            }
            $row = ['idem'=>$key, 'fingerprint'=>$digest, 'merchant_ref'=>$data['referencia'],
                'amount'=>$data['valor'], 'channel'=>$data['canal'] ?? null, 'phone'=>$data['msisdn'],
                'provider_ref'=>null, 'created'=>time(), 'state'=>'AMBIGUO', 'status'=>'pending',
                'phase'=>'RESERVED', 'due'=>time()+120, 'attempts'=>0, 'lease'=>bin2hex(random_bytes(16))];
            $this->store->save($row, 'RESERVED', true);
            $row['phase'] = 'DISPATCHING';
            $this->store->save($row, $row['phase']);
            return [$row, true];
        });
        return $send ? $this->send($row, fn() => $this->client->createCharge($data), true) : $row;
    }

    private function matches(array $row, array $data): bool
    {
        $ref = $data['referencia'] ?? null;
        if (!is_string($ref) || !preg_match('/^[a-zA-Z0-9._-]+$/D', $ref)
            || in_array($ref, ['.', '..', 'por-esclarecer'], true)
            || ($row['provider_ref'] !== null && $row['provider_ref'] !== $ref)
            || ($data['moeda'] ?? null) !== 'MZN' || self::amount($data['valor'] ?? null) !== $row['amount']
            || ($data['msisdn'] ?? null) !== $row['phone']
            || ($row['channel'] !== null && ($data['canal'] ?? null) !== $row['channel'])
            || ($row['merchant_ref'] !== '' && ($data['referencia_do_cliente'] ?? null) !== $row['merchant_ref'])) {
            return false;
        }
        return true;
    }

    private function send(array $attempt, callable $call, bool $post = false): array
    {
        $data = null;
        $rejected = false;
        try {
            $data = $call();
        } catch (ChargeRejected $e) {
            $rejected = $post;
        } catch (RuntimeException|JsonException $e) {
            // Preserve the original attempt for reconciliation.
        }
        return $this->store->atomic(function () use ($attempt, $data, $rejected) {
            $row = $this->find($attempt['idem']);
            if (!$attempt['lease'] || $row['lease'] !== $attempt['lease']) return $row;
            $row['lease'] = null;
            $old = $row['status'];
            $now = time();
            $manual = false;
            $nextCheck = 0;
            if ($rejected) {
                $row['state'] = 'FALHADO';
                $row['status'] = 'failed';
            } elseif ($data && $this->matches($attempt, $data)) {
                $row['provider_ref'] = $data['referencia'];
                $state = $data['estado'] ?? null;
                $info = array_key_exists('confirmacao', $data) ? $data['confirmacao'] : [];
                $manual = !is_array($info) || ($info && array_is_list($info))
                    || (array_key_exists('verificacao_manual', $info) && $info['verificacao_manual'] !== false)
                    || (array_key_exists('confirmada', $info) && $info['confirmada'] !== ($state === 'CONFIRMADO'))
                    || ($state === 'CONFIRMADO' && array_key_exists('pede_atencao', $data) && $data['pede_atencao'] !== false);
                if ($manual) $state = 'AMBIGUO';
                $date = $info['proxima_consulta_em'] ?? null;
                if (is_string($date) && preg_match('/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/D', $date)) {
                    try {
                        $nextCheck = (int)ceil((float)(new \DateTimeImmutable($date))->format('U.u'));
                    } catch (\Exception $e) {
                        $nextCheck = 0;
                    }
                }
                $status = match ($state) {
                    'CONFIRMADO' => 'confirmed',
                    'FALHADO', 'EXPIRADO' => 'failed',
                    'REVERTIDO' => 'reversed',
                    default => 'pending'
                };
                if ($status === 'pending' && !in_array($state, ['CRIADO', 'PENDENTE'], true)) {
                    $state = 'AMBIGUO';
                }
                if ($old === 'pending' || ($old === 'confirmed' && $state === 'REVERTIDO')) {
                    $row['state'] = $state;
                    $row['status'] = $status;
                }
            }
            if ($manual) {
                $row['phase'] = 'MANUAL_REVIEW';
                $row['due'] = 0;
            } elseif ($row['status'] === 'confirmed') {
                $row['watch_until'] ??= $now + $this->window;
                $row['phase'] = 'CONFIRMED';
                $row['due'] = $now < $row['watch_until'] && $nextCheck <= $row['watch_until'] ? max($nextCheck, min($now + 3600, $row['watch_until'])) : 0;
            } elseif ($row['status'] !== 'pending') {
                $row['phase'] = strtoupper($row['status']);
                $row['due'] = 0;
            } elseif ($row['provider_ref'] === null || $row['attempts'] >= 20) {
                $row['phase'] = 'MANUAL_REVIEW';
                $row['due'] = 0;
            } else {
                $row['phase'] = $row['state'] === 'AMBIGUO' ? 'AMBIGUOUS' : 'PENDING';
                $row['due'] = $nextCheck > $now ? $nextCheck : $now + min(3600, 30 * 2 ** $row['attempts']);
            }
            $review = $row['phase'] === 'MANUAL_REVIEW';
            $emit = $old !== $row['status'] || ($review && empty($row['review_alerted']));
            $row['review_alerted'] = $review;
            $this->store->save($row, $row['phase'], false, $emit);
            return $row;
        });
    }

    public function refresh(string $key, ?string $verifiedReference = null): array
    {
        return $this->claim($this->store->tag('key', $key), $verifiedReference, false);
    }

    private function claim(string $token, ?string $reference, bool $automatic): ?array
    {
        [$row, $ref] = $this->store->atomic(function () use ($token, $reference, $automatic) {
            $row = $this->store->load($token) ?? throw new InvalidArgumentException('Cobrança inexistente');
            if ($automatic && (!$row['due'] || $row['due'] > time())) return [null, null];
            if (in_array($row['status'], ['failed','reversed'], true) || ($row['lease'] && $row['due'] > time())) {
                return [$row, null];
            }
            $target = $row['provider_ref'] ?? $reference;
            if ($target === null) {
                if ($row['phase'] !== 'MANUAL_REVIEW') {
                    $row['phase'] = 'MANUAL_REVIEW';
                    $row['review_alerted'] = true;
                    $row['lease'] = null;
                    $row['due'] = 0;
                    $this->store->save($row, $row['phase'], false, true);
                }
                return [$row, null];
            }
            if (!preg_match('/^[a-zA-Z0-9._-]+$/D', $target) || in_array($target, ['.', '..', 'por-esclarecer'], true)) {
                throw new InvalidArgumentException('Referência inválida');
            }
            $row['lease'] = bin2hex(random_bytes(16));
            $row['attempts']++;
            $row['due'] = time()+120;
            $row['phase'] = 'RECONCILING';
            $this->store->save($row, $row['phase']);
            $row['provider_ref'] = $target;
            return [$row, $target];
        });
        return $ref === null ? $row : $this->send($row, fn() => $this->client->getCharge($ref));
    }

    public function reconcile(int $limit = 100): array
    {
        if ($limit < 1 || $limit > 200) throw new InvalidArgumentException('Limite inválido');
        $results = [];
        foreach ($this->store->due(time(), $limit) as $token) {
            $row = $this->claim($token, null, true);
            if ($row) $results[] = $row;
        }
        return $results;
    }

    public function run(int $interval = 60): void
    {
        if ($interval < 1) {
            throw new InvalidArgumentException('Intervalo inválido');
        }
        while (true) {
            $this->reconcile();
            sleep($interval);
        }
    }
}
