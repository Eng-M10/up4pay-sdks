#!/usr/bin/env php
<?php
declare(strict_types=1);

require $_composer_autoload_path ?? __DIR__ . '/vendor/autoload.php';
$api = new Up4Pay\Client(getenv('UP4PAY_TOKEN'), getenv('UP4PAY_BASE_URL'));
(new Up4Pay\Payments($api, getenv('UP4PAY_DB'), getenv('UP4PAY_SCOPE')))->run();
