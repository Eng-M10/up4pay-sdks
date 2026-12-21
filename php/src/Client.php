<?php
declare(strict_types=1);

namespace Up4Pay;

use InvalidArgumentException;
use RuntimeException;

class Client
{
    private string $token;

    public function __construct(
        string $token,
        private string $baseUrl = 'https://up4pay-test.updigital.co.mz/api/v1'
    ) {
        $this->token = preg_replace('/^Bearer +/i', '', trim($token));
        if (!$this->token || preg_match('/\s/', $this->token)) {
            throw new InvalidArgumentException('Token inválido');
        }
        if (!filter_var($baseUrl, FILTER_VALIDATE_URL) ||
            !preg_match('~^https://[^@?#]+$~', $baseUrl)) {
            throw new InvalidArgumentException('URL HTTPS inválido');
        }
    }

    public function storageIdentity(): string
    {
        $parts = explode(':', $this->token, 2);
        return rtrim($this->baseUrl, '/') . '|' . (count($parts) === 2 ? $parts[0] : hash('sha256', $parts[0]));
    }

    public function methods(): array
    {
        return $this->request('/metodos/');
    }

    public function listMethods(): array { return $this->methods(); }

    public function listCharges(?string $desde = null, ?string $estado = null, int $limite = 50): array
    {
        if ($limite < 1 || $limite > 200) {
            throw new InvalidArgumentException('Limite inválido');
        }
        return $this->request('/cobrancas/?' . http_build_query(compact('desde', 'estado', 'limite')));
    }

    public function listUnresolvedCharges(): array
    {
        return $this->request('/cobrancas/por-esclarecer/');
    }

    public function getCharge(string $reference): array
    {
        if (in_array($reference, ['.', '..', 'por-esclarecer'], true) || !preg_match('/^[a-zA-Z0-9._-]+$/D', $reference)) {
            throw new InvalidArgumentException('Referência inválida');
        }
        return $this->request('/cobrancas/' . $reference . '/');
    }

    public function createCharge(array $data): array
    {
        return $this->request('/cobrancas/', self::prepareCharge($data));
    }

    public static function prepareCharge(array $data): array
    {
        $phone = preg_replace('/^258/', '', preg_replace('/[\s()+-]/', '', $data['msisdn'] ?? ''));
        $amount = $data['valor'] ?? null;
        if ((array_key_exists('canal', $data) && !in_array($data['canal'], ['MPESA', 'EMOLA', 'MKESH', 'CARTAO'], true)) ||
            !preg_match('/^8[2-8][0-9]{7}$/D', $phone)) {
            throw new InvalidArgumentException('Canal ou telefone inválido');
        }
        if (!is_string($amount) || !preg_match('/^\d{1,10}(\.\d{1,2})?$/D', $amount)
            || !preg_match('/[1-9]/', $amount)) {
            throw new InvalidArgumentException('Valor inválido');
        }
        if (array_key_exists('metadata', $data) && (!is_array($data['metadata']) || array_is_list($data['metadata']))) {
            throw new InvalidArgumentException('Metadata inválida');
        }
        $data += ['descricao' => 'Pagamento', 'referencia' => ''];
        if (mb_strlen($data['idempotency_key'] ?? '') > 128 || trim($data['idempotency_key'] ?? '') === '' || mb_strlen($data['referencia']) > 80
            || mb_strlen($data['descricao']) > 160) {
            throw new InvalidArgumentException('Dados de cobrança inválidos');
        }
        $data['msisdn'] = $phone;
        $fields = ['canal', 'msisdn', 'valor', 'referencia', 'descricao', 'idempotency_key', 'metadata'];
        return array_intersect_key($data, array_flip($fields));
    }

    private function request(string $path, ?array $data = null): array
    {
        $handle = curl_init(rtrim($this->baseUrl, '/') . $path);
        curl_setopt_array($handle, [
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_TIMEOUT => 30,
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $this->token,
                'Accept: application/json',
                'Content-Type: application/json',
            ],
        ]);
        if ($data !== null) {
            curl_setopt($handle, CURLOPT_POSTFIELDS, json_encode($data, JSON_THROW_ON_ERROR));
        }
        $body = curl_exec($handle);
        $status = curl_getinfo($handle, CURLINFO_RESPONSE_CODE);
        if ($data !== null && $status === 400 && is_string($body)) {
            $errors = json_decode($body, true);
            if (($errors['erro']['codigo'] ?? null) === 'recusado') {
                throw new ChargeRejected('Cobrança recusada', 400);
            }
        }
        if ($body === false || $status < 200 || $status >= 300) {
            throw new RuntimeException('Up4Pay HTTP ' . $status, $status);
        }
        $result = json_decode($body, true, 512, JSON_THROW_ON_ERROR);
        $list = str_starts_with($path, '/cobrancas/?') || $path === '/cobrancas/por-esclarecer/';
        if ($list && isset($result['resultados']) && is_array($result['resultados']) && array_is_list($result['resultados'])) {
            return $result['resultados'];
        }
        if (!is_array($result) || !str_starts_with(ltrim($body), $list ? '[' : '{')) {
            throw new RuntimeException('Resposta inconclusiva');
        }
        if ($path === '/metodos/' && (!is_array($result['metodos'] ?? null) || !array_is_list($result['metodos']))) {
            throw new RuntimeException('Resposta inconclusiva');
        }
        if (!$list && str_starts_with($path, '/cobrancas/') && ($data === null || array_key_exists('ambiente', $result))) {
            $env = parse_url($this->baseUrl, PHP_URL_HOST) === 'up4pay-test.updigital.co.mz' ? 'SANDBOX' : 'PRODUCAO';
            if (($result['ambiente'] ?? null) !== $env) throw new RuntimeException('Ambiente divergente');
        }
        return $result;
    }
}
