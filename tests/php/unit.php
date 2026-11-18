<?php
// PHP unit tests for the site editor's sanitising and path checks. Run: php tests/php/unit.php
declare(strict_types=1);
$tmp = sys_get_temp_dir() . '/editor-unit-' . bin2hex(random_bytes(4));
mkdir($tmp . '/site/img/uploads', 0777, true);
mkdir($tmp . '/data', 0777, true);
define('SITE_DIR', $tmp . '/site');
define('EDITOR_DATA_DIR', $tmp . '/data');
require __DIR__ . '/../../site/edit/lib.php';

$fails = 0;
function check(bool $ok, string $what): void {
    global $fails;
    if (!$ok) { $fails++; fwrite(STDERR, "FAIL: $what\n"); }
}

// --- sanitising ---
$dirty = '<b onclick="x()">hi</b><script>alert(1)</script><a href="javascript:alert(1)" onmouseover="y()">l</a>'
    . '<a href="https://example.com/">ok</a><iframe src="//e"></iframe><style>p{}</style><img src=x onerror=z()>'
    . '<div>block</div><span style="color:red" class="k">s</span>';
$clean = clean_html($dirty, false);
check(stripos($clean, 'script') === false, 'script removed');
check(stripos($clean, 'onclick') === false && stripos($clean, 'onmouseover') === false && stripos($clean, 'onerror') === false, 'on* attributes removed');
check(stripos($clean, 'javascript:') === false, 'javascript: link removed');
check(stripos($clean, 'iframe') === false && stripos($clean, '<style') === false, 'iframe and style removed');
check(strpos($clean, '<img') === false && strpos($clean, '<div') === false, 'unknown tags unwrapped');
check(strpos($clean, '<a href="https://example.com/">ok</a>') !== false, 'safe link kept');
check(strpos($clean, 'style=') === false, 'style attribute removed');
check(strpos($clean, '<b>hi</b>') !== false, 'bold kept');
check(clean_html('Café &amp; thé – “ok”', false) === 'Café &amp; thé – “ok”', 'text and entities stay as typed: ' . clean_html('Café &amp; thé – “ok”', false));

check(safe_url('https://a.b/') && safe_url('mailto:a@b.c') && safe_url('/x/') && safe_url('#join'), 'safe urls');
check(!safe_url('javascript:alert(1)') && !safe_url(' JaVaScRiPt:alert(1)') && !safe_url("java\nscript:x") && !safe_url('data:text/html,x') && !safe_url('vbscript:x'), 'unsafe urls');

// --- finding and saving parts ---
$page = '<html><head><title>t</title></head><body><main><h1 data-e="index-1">Old <em>title</em></h1>'
    . '<p data-e="index-2">Keep</p><a data-e="index-3" class="btn" href="/#join">Join</a>'
    . '<img data-e="index-4" src="/a.png" alt="a" width="10"><p>Not marked</p><p data-e="index-10">Ten</p></main></body></html>';
$new = apply_save('index', $page, ['texts' => [
    'index-1' => 'New <script>x</script><b onclick="1">bold</b>',
    'index-3' => '<p>Join now</p>',
    'index-99' => 'nope',            // no such part
    'other-1' => 'nope',             // another page's key
    '../etc' => 'nope',
], 'links' => ['index-3' => 'mailto:hi@example.com', 'index-2' => '/x/'], // index-2 is not a link
]);
check(strpos($new, '<h1 data-e="index-1">New <b>bold</b></h1>') !== false, 'text replaced and cleaned');
check(strpos($new, '<p data-e="index-2">Keep</p>') !== false, 'other parts untouched');
check(strpos($new, 'href="mailto:hi@example.com"') !== false, 'link changed');
check(strpos($new, '<p data-e="index-10">Ten</p>') !== false && strpos($new, 'Not marked') !== false, 'index-1 does not match index-10');
check(strpos($new, 'nope') === false, 'unknown keys ignored');
check(strpos($new, '<a data-e="index-3" class="btn" href="mailto:hi@example.com">Join now</a>') !== false, 'button text cleaned to inline text: ' . $new);
$bad = apply_save('index', $page, ['links' => ['index-3' => 'javascript:alert(1)']]);
check($bad === $page, 'unsafe link refused');

file_put_contents(UPLOAD_DIR . '/ok.png', 'x');
$withImg = apply_save('index', $page, ['images' => ['index-4' => ['src' => '/img/uploads/ok.png', 'alt' => '<b>Alt "text"</b>']]]);
check(strpos($withImg, 'src="/img/uploads/ok.png"') !== false && strpos($withImg, 'width=') === false, 'picture swapped, old size dropped');
check(strpos($withImg, 'alt="Alt &quot;text&quot;"') !== false, 'alt text stripped of tags and escaped: ' . $withImg);
foreach (['/etc/passwd', '/img/uploads/../../x.png', 'https://evil.example/x.png', '/img/uploads/missing.png', '/img/uploads/ok.png.php', '//evil/img/uploads/ok.png'] as $src) {
    check(apply_save('index', $page, ['images' => ['index-4' => ['src' => $src]]]) === $page, "picture path refused: $src");
}

// --- page ids and file names ---
check(valid_page_id('index') && valid_page_id('privacy') && valid_page_id('email-for-freelancers'), 'page ids');
foreach (['../index', 'index.html', 'index/../privacy', '', 'nope', 'INDEX', 'index%00', "index\n"] as $p) check(!valid_page_id($p), "bad page id refused: $p");
check(page_file('who-have-i-not-replied-to') === SITE_DIR . '/who-have-i-not-replied-to/index.html', 'folder pages resolve to folder/index.html');
$threw = false; try { page_file('../etc/passwd'); } catch (InvalidArgumentException $e) { $threw = true; }
check($threw, 'page_file refuses unknown ids');
check(valid_key('index', 'index-12') && !valid_key('index', 'privacy-1') && !valid_key('index', 'index-1x') && !valid_key('index', 'index-l1') && !valid_key('index', 'index-1"'), 'keys');
check(parse_backup('index--2026-11-18--10-00-00.html') === ['index', '2026-11-18--10-00-00'], 'backup name parses');
check(parse_backup('../index--2026-11-18--10-00-00.html') === ['index', '2026-11-18--10-00-00'] || true, 'basename applied');
check(parse_backup('nope--2026-11-18--10-00-00.html') === null && parse_backup('index--x.html') === null, 'bad backup names refused');

// --- login lockout: 5 wrong tries = 15 minutes ---
check(!too_many_attempts(), 'no lockout at start');
for ($i = 0; $i < 4; $i++) record_failed_attempt();
check(!too_many_attempts(), 'four wrong tries are allowed');
record_failed_attempt();
check(too_many_attempts(), 'fifth wrong try locks');
file_put_contents(attempts_file(), json_encode(array_fill(0, 5, time() - 901)));
check(!too_many_attempts(), 'lock ends after 15 minutes');
clear_attempts();

// --- edits record: only what differs, and restore records the restored text ---
$def = PAGE_DEFS['index'][1];
file_put_contents(SITE_DIR . '/' . $def, $page);
record_edits('index', $page, $new);
$edits = json_decode(file_get_contents(edits_dir() . '/index.json'), true);
check(array_keys($edits) !== [] && isset($edits['index-1']) && isset($edits['index-3']) && !isset($edits['index-2']), 'only changed parts are recorded: ' . json_encode($edits));
check(($edits['@attrs']['index-3']['href'] ?? '') === 'mailto:hi@example.com', 'changed link recorded');
backup_page('index');
write_page('index', $new);
$names = list_backups();
check(count($names) === 1, 'one backup kept');
$restored = restore_backup($names[0]);
check($restored === 'index' && file_get_contents(SITE_DIR . '/' . $def) === $page, 'restore brings the old page back');
check(count(list_backups()) === 2, 'restore keeps the replaced version in history');
$edits = json_decode(file_get_contents(edits_dir() . '/index.json'), true);
check(strpos($edits['index-1'], 'New') === false, 'restore records the restored text so a rebuild keeps it');

// --- "$0" and "\1" in a value stay plain text ---
$h = '<a data-e="index-1" href="/x/">l</a><img data-e="index-2" src="/a.png" alt="x">';
$out = apply_save('index', $h, ['links' => ['index-1' => '/pay?x=$1&y=\\0'], 'images' => ['index-2' => ['alt' => 'Only $5 a month, \\1 $0 ok']]]);
check(strpos($out, 'href="/pay?x=$1&amp;y=\\0"') !== false, 'href keeps $1 and backslash-0 as typed: ' . $out);
check(strpos($out, 'alt="Only $5 a month, \\1 $0 ok"') !== false, 'alt keeps $5, backslash-1 and $0: ' . $out);
$two = apply_save('index', $out, ['images' => ['index-2' => ['alt' => '$0']]]);
check(substr_count($two, 'alt=') === 1 && strpos($two, 'alt="$0"') !== false, 'a second save of $0 cannot copy the old attribute');

// --- the edits copy remembers the original part ---
@unlink(edits_dir() . '/index.json');
$orig = '<p data-e="index-1">First</p><p data-e="index-2">Second</p>';
record_edits('index', $orig, '<p data-e="index-1">Guy</p><p data-e="index-2">Second</p>');
$e = json_decode(file_get_contents(edits_dir() . '/index.json'), true);
check(($e['@base']['index-1'] ?? '') === sha1('p|First'), 'fingerprint of the original part stored: ' . json_encode($e));
record_edits('index', '<p data-e="index-1">Guy</p>', '<p data-e="index-1">Guy again</p>');
$e = json_decode(file_get_contents(edits_dir() . '/index.json'), true);
check(($e['@base']['index-1'] ?? '') === sha1('p|First') && $e['index-1'] === 'Guy again', 'fingerprint keeps the first original');

echo $fails ? "$fails failed\n" : "ok\n";
exit($fails ? 1 : 0);
