<?php
namespace Up4Pay;
use RuntimeException;
use Exception;
use InvalidArgumentException;
function time(): int { return $GLOBALS['clock'] ?? \time(); }
require __DIR__ . '/src/Store.php';
require __DIR__ . '/src/Client.php';
require __DIR__ . '/src/ChargeRejected.php';
require __DIR__ . '/src/Payments.php';

use Up4Pay\Client;
use Up4Pay\Payments;

function check(bool $condition): void {
    if (!$condition) throw new Exception("Test failed");
}

$api = new class('fake') extends Client {
    public int $calls = 0;
    public array $result;
    public function createCharge(array $data): array {
        if ($data['idempotency_key'] === 'bad') throw new ChargeRejected();
        if (++$this->calls > 1) throw new RuntimeException('timeout');
        return $this->result;
    }
    public function getCharge(string $reference): array { return $this->result; }
};
if (!getenv('UP4PAY_STORAGE_KEY')) putenv('UP4PAY_STORAGE_KEY=' . bin2hex(random_bytes(32)));
$scope = bin2hex(random_bytes(12));
$db = getenv('SDK_TEST_DB') ?: tempnam(sys_get_temp_dir(), 'sdk');
$data = ['msisdn'=>'840000001', 'valor'=>'1', 'referencia'=>'order', 'idempotency_key'=>'k'];
$result = ['referencia'=>'p.1', 'moeda'=>'MZN', 'valor'=>'1.00', 'msisdn'=>$data['msisdn'],
           'referencia_do_cliente'=>'order', 'estado'=>'PENDENTE'];
$api->result = $result;
$p = new Payments($api, $db, $scope);
check($p->createCharge($data)['status'] === 'pending');
unset($p);
$p = new Payments($api, $db, $scope);
$p->createCharge($data);
foreach ([['valor'=>'2'], ['idempotency_key'=>'other']] as $change) {
    try {
        $p->createCharge($change + $data);
        throw new Exception('Expected conflict');
    } catch (InvalidArgumentException|RuntimeException $e) { unset($e); }
}
check($api->calls === 1);
foreach ([['valor'=>'2'], ['referencia'=>'other'], ['estado'=>'NEW']] as $change) {
    $api->result = $change + ['estado'=>'CONFIRMADO'] + $result;
    $clock = $p->find('k')['due'] + 1;
check($p->reconcile()[0]['status'] === 'pending');
}
$api->result = ['estado'=>'CONFIRMADO'] + $result;
$clock = $p->find('k')['due'] + 1;
check($p->reconcile()[0]['status'] === 'confirmed');
check($p->reconcile() === []);
unset($p);
$p = new Payments($api, $db, $scope);
$event = $p->nextEvent();
check($event === $p->nextEvent());
check($event['status'] === 'confirmed');
check(!$p->ack('wrong') && $p->ack($event['id']) && !$p->ack($event['id']));
check($p->history('k')[0]['kind'] === 'RESERVED');
try {
    $p->createCharge(['idempotency_key'=>'again'] + $data);
    throw new Exception('Expected conflict');
} catch (RuntimeException $e) { unset($e); }
$api->result = $result;
check($p->refresh('k')['status'] === 'confirmed');
$api->result = ['estado'=>'REVERTIDO'] + $result;
check($p->refresh('k')['status'] === 'reversed');
check($p->redactPhone('k', $p->find('k')['created']+1));
check($p->find('k')['phone'] === null);
$next = ['idempotency_key'=>'new', 'referencia'=>'order2'] + $data;
$p->createCharge($next);
check($p->createCharge($next)['provider_ref'] === null);
check($api->calls === 2);
$api->result = ['referencia'=>'p2', 'referencia_do_cliente'=>'order2'] + $result;
check($p->refresh('new', 'p2')['provider_ref'] === 'p2');
unset($p);
$p = new Payments($api, $db, $scope);
check($p->createCharge(['idempotency_key'=>'bad'] + $data)['status'] === 'failed');
unset($p);
$cases = __DIR__ . '/../contracts/payment-cases.json';
if (!is_file($cases)) $cases = __DIR__ . '/contracts/payment-cases.json';
putenv('UP4PAY_REVERSAL_WINDOW_SECONDS=90');
foreach (json_decode(file_get_contents($cases), true, 512, JSON_THROW_ON_ERROR) as $case) {
    $clock = 1700000000;
    $api->calls = 0;
    $api->result = $case['response'] + $result;
    $p = new Payments($api, $db, bin2hex(random_bytes(12)));
    $row = $p->createCharge($data);
    foreach (['phase','status','due'] as $field) check($row[$field] === $case[$field]);
    if ($row['phase'] === 'MANUAL_REVIEW') {
        $event = $p->nextEvent();
        check($event['phase'] === 'MANUAL_REVIEW');
        $p->ack($event['id']);
        $p->refresh('k');
        check($p->nextEvent() === null);
    }
    if ($row['status'] === 'confirmed') {
        $p->ack($p->nextEvent()['id']);
        $api->result = ['estado'=>'CONFIRMADO', 'confirmacao'=>['confirmada'=>false]] + $result;
        check($p->refresh('k')['phase'] === 'MANUAL_REVIEW');
        check($p->nextEvent()['status'] === 'pending');
        $p->ack($p->nextEvent()['id']);
        $api->result = $case['response'] + $result;
        check($p->refresh('k')['due'] === $row['due']);
        $clock = $row['due'] - 1;
        check($p->reconcile() === []);
        $clock++;
        $api->result = ['estado'=>'REVERTIDO'] + $result;
        check($p->reconcile()[0]['status'] === 'reversed');
        check($p->reconcile() === []);
    }
    unset($p);
}
if (!getenv('SDK_TEST_DB')) {
    check(!str_contains(file_get_contents($db), '840000001'));
    try {
        new Payments(new Client('other'), $db, $scope);
        throw new Exception('Expected scope mismatch');
    } catch (RuntimeException $e) { unset($e); }
    gc_collect_cycles();
    check(unlink($db));
}
echo "OK\n";
