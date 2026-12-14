<?php
require '/src/vendor/autoload.php';
$input = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
$ok = Composer\Semver\Semver::satisfies($input['args']['version'], '^2.0');
echo json_encode(['ok'=>$ok, 'state'=>$input['state'], 'kernel'=>php_uname('r'),
  'boot'=>trim(file_get_contents('/proc/sys/kernel/random/boot_id')),
  'source'=>file_exists('/src/main.php'), 'writable'=>is_writable('/src/out/app.php'),
  'routes'=>count(file('/proc/net/route')) - 1], JSON_THROW_ON_ERROR);
