<?php

declare(strict_types=1);

// Demo front page of the GitOps comparison: it shows WHAT IS DEPLOYED (image version, environment, pod), so a rollout is visible.
// One file, no framework, no database, no JavaScript, no external request. Contract: docs/app-contract.md.

$facts = [
    'app' => getenv('APP_NAME') ?: 'php-web-app',
    'version' => getenv('APP_VERSION') ?: 'dev',
    'environment' => getenv('ENVIRONMENT') ?: 'development',
    'php' => PHP_VERSION,
    'hostname' => (string) gethostname(),
];

$path = parse_url($_SERVER['REQUEST_URI'] ?? '/', PHP_URL_PATH) ?: '/';

if ($path === '/api/info') {
    header('Content-Type: application/json');
    echo json_encode($facts, JSON_UNESCAPED_SLASHES) . "\n";
    exit;
}

if ($path !== '/') {
    http_response_code(404);
    header('Content-Type: text/plain; charset=utf-8');
    echo "404 not found\n";
    exit;
}

$e = static fn (string $value): string => htmlspecialchars($value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
$badges = ['dev' => '#1e6fd9', 'qa' => '#c77d00', 'prod' => '#1a8a3f'];
$badge = $badges[strtolower($facts['environment'])] ?? '#5b6670';
$now = gmdate('Y-m-d H:i:s') . ' UTC';

header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: no-store');
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="5">
<title><?= $e($facts['app']) ?> · <?= $e($facts['version']) ?></title>
<style>
  body { margin: 0; min-height: 100vh; display: grid; place-items: center; background: #f3f5f7; color: #1c2329;
         font: 16px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
  main { width: min(32rem, 92vw); background: #fff; border-radius: 14px; padding: 2rem; box-shadow: 0 4px 20px rgba(0, 0, 0, .08); }
  h1 { margin: 0 0 .25rem; font-size: 1.4rem; }
  p.sub { margin: 0 0 1.5rem; color: #5b6670; }
  .version { display: inline-block; font: 600 2rem/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; padding: .3rem .8rem;
             background: #eef2f6; border-radius: 10px; }
  .env { display: inline-block; margin-left: .6rem; padding: .25rem .7rem; border-radius: 999px; color: #fff; font-weight: 600;
         text-transform: uppercase; letter-spacing: .05em; background: <?= $e($badge) ?>; }
  table { width: 100%; margin-top: 1.5rem; border-collapse: collapse; }
  th, td { text-align: left; padding: .45rem 0; border-top: 1px solid #e6eaee; }
  th { width: 8rem; color: #5b6670; font-weight: 500; }
  td { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-all; }
  footer { margin-top: 1.25rem; font-size: .8rem; color: #8a949d; }
</style>
</head>
<body>
<main>
  <h1><?= $e($facts['app']) ?></h1>
  <p class="sub">GitOps demo: this page shows what is deployed.</p>
  <div><span class="version"><?= $e($facts['version']) ?></span><span class="env"><?= $e($facts['environment']) ?></span></div>
  <table>
    <tr><th>App</th><td><?= $e($facts['app']) ?></td></tr>
    <tr><th>Image version</th><td><?= $e($facts['version']) ?></td></tr>
    <tr><th>Environment</th><td><?= $e($facts['environment']) ?></td></tr>
    <tr><th>Pod</th><td><?= $e($facts['hostname']) ?></td></tr>
    <tr><th>PHP</th><td><?= $e($facts['php']) ?></td></tr>
    <tr><th>Rendered</th><td><?= $e($now) ?></td></tr>
  </table>
  <footer>nginx → php-fpm · refreshes every 5 s · JSON: <code>/api/info</code></footer>
</main>
</body>
</html>
