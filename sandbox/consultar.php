<?php
// Consulta exclusiva da sandbox. Não inicia pagamentos.
declare(strict_types=1);

require __DIR__ . '/../php/src/Client.php';
$token = preg_replace('/^Bearer +/i', '', trim((string)getenv('UP4PAY_TOKEN')));
$ref = $argv[1] ?? '';
if (!str_starts_with($token, 'up4_pk_test') || !preg_match('/^UP4[A-Za-z0-9._-]+$/D', $ref)) {
    fwrite(STDERR, "Defina UP4PAY_TOKEN da sandbox e passe a referência como argumento.\n");
    exit(1);
}
try {
    $api = new Up4Pay\Client($token);
    $r = $api->getCharge($ref);
    if (($r['referencia'] ?? null) !== $ref || ($r['ambiente'] ?? null) !== 'SANDBOX') {
        throw new RuntimeException();
    }
    echo json_encode([
        'referencia' => $ref,
        'estado' => $r['estado'],
        'confirmada' => $r['confirmacao']['confirmada'] ?? null,
        'pede_atencao' => $r['pede_atencao'] ?? null,
        'proxima_consulta_em' => $r['confirmacao']['proxima_consulta_em'] ?? null,
    ], JSON_THROW_ON_ERROR), PHP_EOL;
} catch (Throwable $e) {
    fwrite(STDERR, "Não foi possível confirmar o estado. Não repita a cobrança.\n");
    exit(2);
}
