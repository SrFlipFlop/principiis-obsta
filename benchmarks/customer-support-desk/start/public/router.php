<?php

declare(strict_types=1);

use Relay\App;
use Relay\Problem;
use Relay\Store;

$path = explode('?', $_SERVER['REQUEST_URI'] ?? '/', 2)[0];
if (PHP_SAPI === 'cli-server' && in_array($path, ['/app.css', '/drafts.js'], true)) {
    return false;
}

require dirname(__DIR__) . '/vendor/autoload.php';

umask(0077);
ini_set('display_errors', '0');
$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';
$isApi = $path === '/api' || str_starts_with($path, '/api/');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');
header("Content-Security-Policy: default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'");

try {
    (new App(new Store()))->run($method, $path, $isApi);
} catch (Problem $error) {
    if ($isApi) {
        App::json(['error' => $error->getMessage(), ...($error->fields ? ['fields' => $error->fields] : [])], $error->status);
    } else {
        App::errorPage($error->status, $error->getMessage());
    }
} catch (Throwable $error) {
    error_log((string) $error);
    if ($isApi) {
        App::json(['error' => 'The support desk could not complete this request.'], 500);
    } else {
        App::errorPage(500, 'The support desk could not complete this request.');
    }
}
