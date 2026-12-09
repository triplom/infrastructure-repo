<?php

declare(strict_types=1);

header('Content-Type: application/json');
echo json_encode([
    'app' => getenv('APP_NAME') ?: 'php-web-app',
    'version' => getenv('APP_VERSION') ?: 'dev',
    'environment' => getenv('ENVIRONMENT') ?: 'development',
    'php' => PHP_VERSION,
    'hostname' => gethostname(),
], JSON_UNESCAPED_SLASHES) . "\n";
