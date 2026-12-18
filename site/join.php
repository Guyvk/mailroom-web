<?php
// Mailroom waitlist: stores one line per signup in ../private/ (outside the web folder).
// No database, no third party. Answers JSON to fetch(), or redirects a plain form post.
declare(strict_types=1);

const STORE_DIR = __DIR__ . '/../private/mailroom-waitlist';
const STORE     = STORE_DIR . '/waitlist.csv';
const RATE      = STORE_DIR . '/rate.json';
const MAX_PER_IP_HOUR = 30;
const MAX_LINES = 20000;
const NOTIFY_TO = 'hello@mailroom.studio';
const APP_INVITE = 'https://app.mailroom.studio/waitlist/invite';   // the app mails a beta invite at once

$wantsJson = stripos($_SERVER['HTTP_ACCEPT'] ?? '', 'application/json') !== false;

function answer(bool $ok, string $error = '', bool $already = false, int $code = 200): void {
    global $wantsJson;
    if ($wantsJson) {
        http_response_code($code);
        header('Content-Type: application/json; charset=utf-8');
        header('Cache-Control: no-store');
        echo json_encode(['ok' => $ok, 'error' => $error, 'already' => $already]);
    } else {
        header('Location: /?joined=' . ($ok ? '1' : '0') . '#join', true, 303);
    }
    exit;
}

function clean(string $key, int $max): string {
    $v = trim((string)($_POST[$key] ?? ''));
    $v = preg_replace('/[\x00-\x1F\x7F]/u', ' ', $v) ?? '';
    // Neutralise spreadsheet formulas when the CSV is opened in Excel/Numbers.
    if ($v !== '' && strpbrk($v[0], '=+-@') !== false) { $v = "'" . $v; }
    return mb_substr($v, 0, $max);
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') { answer(false, 'Use the form on the page.', false, 405); }

// Honeypot: bots fill every field. Pretend it worked.
if (trim((string)($_POST['website'] ?? '')) !== '') { answer(true); }

$email = strtolower(trim((string)($_POST['email'] ?? '')));
if (strlen($email) > 200 || !filter_var($email, FILTER_VALIDATE_EMAIL)) {
    answer(false, 'That email address does not look right.', false, 400);
}
if (($_POST['consent'] ?? '') !== 'yes') {
    answer(false, 'Tick the box so we may email you about the launch.', false, 400);
}

if (!is_dir(STORE_DIR) && !@mkdir(STORE_DIR, 0700, true)) {
    answer(false, 'The list cannot be saved right now. Try again later.', false, 500);
}

$fh = @fopen(STORE, 'c+');
if (!$fh || !flock($fh, LOCK_EX)) { answer(false, 'The list cannot be saved right now. Try again later.', false, 500); }

// Rate limit per IP (hashed, never stored in clear), kept under the same lock.
$ipHash = hash('sha256', ($_SERVER['REMOTE_ADDR'] ?? '') . '|mailroom');
$now = time();
$rate = is_file(RATE) ? (json_decode((string)file_get_contents(RATE), true) ?: []) : [];
foreach ($rate as $k => $times) {
    $rate[$k] = array_values(array_filter((array)$times, fn($t) => $t > $now - 3600));
    if (!$rate[$k]) unset($rate[$k]);
}
if (count($rate[$ipHash] ?? []) >= MAX_PER_IP_HOUR) {
    flock($fh, LOCK_UN); fclose($fh);
    answer(false, 'Too many tries from here. Try again in an hour.', false, 429);
}
$rate[$ipHash][] = $now;
file_put_contents(RATE, json_encode($rate), LOCK_EX);

// Already on the list?
$lines = 0;
rewind($fh);
while (($row = fgetcsv($fh, 0, ',', '"', '\\')) !== false) {
    $lines++;
    if (isset($row[1]) && strtolower($row[1]) === $email) {
        flock($fh, LOCK_UN); fclose($fh);
        answer(true, '', true);
    }
}
if ($lines >= MAX_LINES) { flock($fh, LOCK_UN); fclose($fh); answer(false, 'The list is full for now.', false, 503); }

fseek($fh, 0, SEEK_END);
if ($lines === 0) { fputcsv($fh, ['joined_utc', 'email', 'name', 'mailboxes', 'uses_now', 'consent'], ',', '"', '\\'); }
fputcsv($fh, [
    gmdate('Y-m-d H:i:s'),
    $email,
    clean('name', 100),
    clean('boxes', 20),
    clean('now', 200),
    'launch-email',
], ',', '"', '\\');
fflush($fh);
flock($fh, LOCK_UN);
fclose($fh);
@chmod(STORE, 0600);

// Beta invite: the app makes a code for this address only and mails the welcome + invite.
// A failed call never fails the signup; the notice below says what happened.
function app_invite(string $email, string $uses): string {
    $data = http_build_query(['email' => $email, 'now' => $uses]);
    if (function_exists('curl_init')) {
        $ch = curl_init(APP_INVITE);
        curl_setopt_array($ch, [CURLOPT_POST => true, CURLOPT_POSTFIELDS => $data, CURLOPT_RETURNTRANSFER => true,
            CURLOPT_TIMEOUT => 15, CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_HTTPHEADER => ['Content-Type: application/x-www-form-urlencoded', 'Accept: application/json']]);
        $out = curl_exec($ch);
        $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        curl_close($ch);
    } else {
        $ctx = stream_context_create(['http' => ['method' => 'POST', 'timeout' => 15, 'ignore_errors' => true,
            'header' => "Content-Type: application/x-www-form-urlencoded\r\nAccept: application/json\r\n",
            'content' => $data]]);
        $out = @file_get_contents(APP_INVITE, false, $ctx);
        $code = 0;
        foreach (($http_response_header ?? []) as $h) {
            if (preg_match('#^HTTP/\S+\s+(\d{3})#', $h, $m)) { $code = (int)$m[1]; }
        }
    }
    $ok = $code === 200 && is_string($out) && (json_decode($out, true)['ok'] ?? false) === true;
    return $ok ? 'sent by the app (none if this address already had an account or invite)'
               : "FAILED (HTTP $code): send it by hand in /admin";
}
$invite = app_invite($email, clean('now', 200));

// Tell Guy. A failed notice never fails the signup.
$who  = clean('name', 100);
$body = "New Mailroom waitlist signup\n\n"
      . "Email: $email\n"
      . "Name: " . ($who !== '' ? $who : '-') . "\n"
      . "Mailboxes: " . (clean('boxes', 20) ?: '-') . "\n"
      . "Uses now: " . (clean('now', 200) ?: '-') . "\n\n"
      . "Beta invite: " . $invite . "\n"
      . "Total on the list: " . max(1, $lines) . "\n";
@mail(NOTIFY_TO, 'Waitlist: ' . $email, $body,
      "From: Mailroom <" . NOTIFY_TO . ">\r\nReply-To: $email\r\nContent-Type: text/plain; charset=utf-8",
      '-f' . NOTIFY_TO);

answer(true);
