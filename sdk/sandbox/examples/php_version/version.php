<?php
require __DIR__ . '/vendor/autoload.php';

use Composer\Semver\Semver;

$result = Semver::satisfies($argv[1], '^2.0') ? 'accepted' : 'rejected';
$calls = fopen('php://fd/3', 'w');
$replies = fopen('php://fd/4', 'r');
$request = [
    'name' => 'tools.wiki_parse_markdown',
    'kwargs' => ['markdown' => "Version $argv[1] is $result"],
];
fwrite($calls, json_encode($request, JSON_THROW_ON_ERROR) . "\n");
fflush($calls);
$reply = json_decode(fgets($replies), true, flags: JSON_THROW_ON_ERROR);
if ($reply['status'] !== 'ok') {
    throw new RuntimeException('Wiki check failed');
}
$count = $reply['result']['notice_count'];
echo json_encode(['text' => "$result\nWiki notices: $count"], JSON_THROW_ON_ERROR);
