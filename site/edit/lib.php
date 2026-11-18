<?php
// The site editor: shared settings, login, and the code that writes changes into the pages.

declare(strict_types=1);

// Every editable page: id => [label, file inside the site folder, address on the live site].
// Only these ids are ever accepted from the browser, so no request can name another file.
const PAGE_DEFS = [
    'index' => ['Home', 'index.html', '/'],
    'who-have-i-not-replied-to' => ["Who haven't I replied to?", 'who-have-i-not-replied-to/index.html', '/who-have-i-not-replied-to/'],
    'email-follow-up-reminders' => ['Follow-up reminders', 'email-follow-up-reminders/index.html', '/email-follow-up-reminders/'],
    'multiple-inboxes-one-view' => ['Several inboxes, one view', 'multiple-inboxes-one-view/index.html', '/multiple-inboxes-one-view/'],
    'email-for-freelancers' => ['For freelancers', 'email-for-freelancers/index.html', '/email-for-freelancers/'],
    'simple-crm-for-freelancers' => ['A simple CRM for freelancers', 'simple-crm-for-freelancers/index.html', '/simple-crm-for-freelancers/'],
    'privacy' => ['Privacy', 'privacy/index.html', '/privacy/'],
];
define('PAGES', array_map(fn($d) => $d[0], PAGE_DEFS));
// Tests define these two before loading this file.
if (!defined('SITE_DIR')) define('SITE_DIR', dirname(__DIR__));
if (!defined('UPLOAD_DIR')) define('UPLOAD_DIR', SITE_DIR . '/img/uploads');
const MAX_BACKUPS = 60;
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
const MAX_IMAGE_SIDE = 2000;
const SESSION_SECONDS = 8 * 3600;
const LOCKOUT_TRIES = 5;
const LOCKOUT_SECONDS = 900;

// Private files (password, backups, copy of every edit) live outside the website, in the
// "private" folder next to public_html (Hestia has one). If there is none they go in
// edit/data, which gets a deny-all .htaccess.
function private_root(): ?string {
    if (defined('EDITOR_DATA_DIR')) return null;
    $private = dirname(SITE_DIR) . '/private';
    return (is_dir($private) && is_writable($private)) ? $private : null;
}

function data_dir(): string {
    if (defined('EDITOR_DATA_DIR')) $dir = EDITOR_DATA_DIR;
    else $dir = private_root() ? private_root() . '/site-editor' : __DIR__ . '/data';
    if (!is_dir($dir)) {
        mkdir($dir, 0700, true);
        if (!private_root() && !defined('EDITOR_DATA_DIR')) file_put_contents($dir . '/.htaccess', "Require all denied\n");
    }
    return $dir;
}

/** Where every save also leaves key -> html files, for the Mac side build to pick up. */
function edits_dir(): string {
    $d = private_root() ? private_root() . '/edits' : data_dir() . '/edits';
    if (!is_dir($d)) mkdir($d, 0700, true);
    return $d;
}

function config_file(): string { return data_dir() . '/config.php'; }

function load_config(): ?array {
    $f = config_file();
    return is_file($f) ? (require $f) : null;
}

function save_config(array $c): void {
    $f = config_file();
    file_put_contents($f, "<?php\nreturn " . var_export($c, true) . ";\n", LOCK_EX);
    chmod($f, 0600);
}

function start_session(): void {
    if (session_status() === PHP_SESSION_ACTIVE) return;
    $https = !empty($_SERVER['HTTPS']) && $_SERVER['HTTPS'] !== 'off'
        || ($_SERVER['HTTP_X_FORWARDED_PROTO'] ?? '') === 'https';
    session_name('site_editor');
    session_set_cookie_params([
        'lifetime' => 0, 'path' => rtrim(dirname($_SERVER['SCRIPT_NAME'] ?? '/edit/x.php'), '/') . '/',
        'secure' => $https, 'httponly' => true, 'samesite' => 'Strict',
    ]);
    session_start();
    if (empty($_SESSION['csrf'])) $_SESSION['csrf'] = bin2hex(random_bytes(32));
}

function logged_in(): bool {
    start_session();
    return !empty($_SESSION['user']) && ($_SESSION['expires'] ?? 0) > time();
}

function require_login(): void {
    if (!logged_in()) {
        header('Location: ./');
        exit;
    }
    $_SESSION['expires'] = time() + SESSION_SECONDS;
}

function check_csrf(bool $json = false): void {
    start_session();
    $sent = $_SERVER['HTTP_X_CSRF'] ?? ($_POST['csrf'] ?? '');
    if (!is_string($sent) || !hash_equals($_SESSION['csrf'], $sent)) {
        http_response_code(403);
        exit($json ? json_encode(['error' => 'Session expired. Reload the page and try again.']) : 'Session expired. Reload the page and try again.');
    }
}

function h(string $s): string { return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }

// --- Login attempts: after 5 wrong passwords in 15 minutes, wait 15 minutes. ---

function attempts_file(): string { return data_dir() . '/attempts.json'; }

/**
 * Held until the request ends: checking, counting and verifying a password happen one request at a
 * time, so parallel guesses cannot slip past the limit.
 */
function attempt_lock(): void {
    static $handle = null;
    if ($handle) return;
    $handle = fopen(data_dir() . '/attempts.lock', 'c');
    if ($handle) flock($handle, LOCK_EX);
}

function recent_attempts(): array {
    $a = json_decode((string)@file_get_contents(attempts_file()), true) ?: [];
    return array_values(array_filter($a, fn($t) => is_int($t) && $t > time() - LOCKOUT_SECONDS));
}

function too_many_attempts(): bool { return count(recent_attempts()) >= LOCKOUT_TRIES; }

function record_failed_attempt(): ?bool {
    $a = recent_attempts();
    $a[] = time();
    file_put_contents(attempts_file(), json_encode($a), LOCK_EX);
    return null;   // always null: lets a caller count first and verify second in one condition
}

function clear_attempts(): void { @unlink(attempts_file()); }

// --- Pages ---

function page_file(string $page): string {
    if (!isset(PAGE_DEFS[$page])) throw new InvalidArgumentException('Unknown page');
    return SITE_DIR . '/' . PAGE_DEFS[$page][1];
}

/** Page ids are only ever letters, digits and single hyphens. */
function valid_page_id(string $page): bool {
    return (bool)preg_match('/^[a-z0-9]+(-[a-z0-9]+)*$/', $page) && isset(PAGE_DEFS[$page]);
}

/** A key as written by build.py: "<page>-<n>", never anything else. */
function valid_key(string $page, string $key): bool {
    return (bool)preg_match('/^' . preg_quote($page, '/') . '-\d+$/', $key);
}

/**
 * Finds the element carrying the attribute $attr="$id" and returns the byte
 * positions of its opening tag and its contents. Works on the page's own text,
 * so everything outside the edited element stays exactly as it was.
 */
function find_element(string $html, string $attr, string $id): ?array {
    $needle = $attr . '="' . $id . '"';
    $at = strpos($html, $needle);
    if ($at === false || strpos($html, $needle, $at + 1) !== false) return null;
    $open = strrpos(substr($html, 0, $at), '<');
    if (!preg_match('/^<([a-z0-9]+)/i', substr($html, $open, 20), $m)) return null;
    $tag = strtolower($m[1]);
    $openEnd = strpos($html, '>', $at) + 1;
    $el = ['tag' => $tag, 'open' => $open, 'openEnd' => $openEnd, 'inner' => null, 'innerEnd' => null];
    if (in_array($tag, ['img', 'br', 'hr', 'input', 'source'], true)) return $el;
    // Walk forward, counting nested elements with the same name.
    $depth = 1;
    $pos = $openEnd;
    $re = '/<(\/?)' . $tag . '\b[^>]*>/i';
    while ($depth > 0 && preg_match($re, $html, $mm, PREG_OFFSET_CAPTURE, $pos)) {
        $depth += $mm[1][0] === '/' ? -1 : 1;
        $pos = $mm[0][1] + strlen($mm[0][0]);
        if ($depth === 0) {
            $el['inner'] = $openEnd;
            $el['innerEnd'] = $mm[0][1];
            return $el;
        }
    }
    return null;
}

function set_inner(string $html, string $attr, string $id, string $inner): string {
    $el = find_element($html, $attr, $id);
    if (!$el || $el['inner'] === null) throw new RuntimeException("Part $id not found");
    return substr($html, 0, $el['inner']) . $inner . substr($html, $el['innerEnd']);
}

function set_attr(string $html, string $id, string $name, string $value): string {
    $el = find_element($html, 'data-e', $id);
    if (!$el) throw new RuntimeException("Part $id not found");
    $tagText = substr($html, $el['open'], $el['openEnd'] - $el['open']);
    $quoted = $name . '="' . h($value) . '"';
    $re = '/\s' . preg_quote($name, '/') . '="[^"]*"/';
    // Callbacks, never a replacement string: "$0" or "\1" in a value must stay plain text.
    $new = preg_match($re, $tagText)
        ? preg_replace_callback($re, fn($m) => ' ' . $quoted, $tagText, 1)
        : preg_replace_callback('/(\s*\/?>)$/', fn($m) => ' ' . $quoted . $m[1], $tagText, 1);
    // A new picture has its own size: drop the old one so the browser measures it.
    if ($name === 'src') $new = preg_replace('/\s(srcset|width|height)="[^"]*"/', '', $new);
    return substr($html, 0, $el['open']) . $new . substr($html, $el['openEnd']);
}

// --- Cleaning what the browser sends: only plain formatting and links survive. ---

const INLINE_TAGS = ['a', 'em', 'strong', 'b', 'i', 'br', 'span', 'small', 's'];
const BLOCK_TAGS = ['div', 'p', 'h3', 'h4', 'h5', 'li'];

function clean_html(string $in, bool $allowBlocks): string {
    $allowed = $allowBlocks ? array_merge(INLINE_TAGS, BLOCK_TAGS) : INLINE_TAGS;
    $doc = new DOMDocument();
    libxml_use_internal_errors(true);
    $doc->loadHTML('<?xml encoding="UTF-8"?><div id="root">' . $in . '</div>', LIBXML_HTML_NOIMPLIED | LIBXML_HTML_NODEFDTD);
    libxml_clear_errors();
    $root = $doc->getElementById('root');
    if (!$root) return '';
    clean_node($root, $allowed);
    $out = '';
    foreach ($root->childNodes as $child) $out .= $doc->saveHTML($child);
    return trim($out) === '' ? '' : $out;
}

function clean_node(DOMNode $node, array $allowed): void {
    foreach (iterator_to_array($node->childNodes) as $child) {
        if ($child instanceof DOMText) continue;
        if (!$child instanceof DOMElement) { $node->removeChild($child); continue; }
        $tag = strtolower($child->tagName);
        if (in_array($tag, ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'textarea', 'svg', 'math'], true)) {
            $node->removeChild($child);
            continue;
        }
        clean_node($child, $allowed);
        if (!in_array($tag, $allowed, true)) {
            // Keep the words, drop the unknown wrapper.
            while ($child->firstChild) $node->insertBefore($child->firstChild, $child);
            $node->removeChild($child);
            continue;
        }
        foreach (iterator_to_array($child->attributes) as $attr) {
            $name = strtolower($attr->name);
            $keep = in_array($name, ['class', 'title', 'aria-hidden'], true)
                || ($tag === 'a' && $name === 'href' && safe_url($attr->value));
            if (!$keep) $child->removeAttribute($attr->name);
        }
        if ($tag === 'a' && $child->hasAttribute('href') && preg_match('#^https?://#', $child->getAttribute('href'))) {
            $child->removeAttribute('target');
        }
    }
}

function safe_url(string $u): bool {
    $u = trim($u);
    return (bool)preg_match('#^(https?://|mailto:|tel:|\#|\./|[a-z0-9_-]+\.html|/)#i', $u) && !preg_match('#^\s*javascript:#i', $u);
}

// --- Backups: every save and every restore keeps the version it replaces. ---

const BACKUP_PATTERN = '/^([a-z0-9]+(?:-[a-z0-9]+)*)--(\d{4}-\d\d-\d\d--\d\d-\d\d-\d\d)\.html$/';
const KEEP_BACKUPS_PER_PAGE = 40;

function backup_dir(): string {
    $d = data_dir() . '/backups';
    if (!is_dir($d)) mkdir($d, 0700, true);
    return $d;
}

function backup_page(string $page): void {
    // Two saves in one second would share a name: step to the next free second so no version is lost.
    $t = time();
    while (is_file(backup_dir() . '/' . ($name = $page . '--' . date('Y-m-d--H-i-s', $t) . '.html'))) $t++;
    copy(page_file($page), backup_dir() . '/' . $name);
    $mine = array_values(array_filter(glob(backup_dir() . '/' . $page . '--*.html') ?: [],
        fn($f) => preg_match(BACKUP_PATTERN, basename($f), $m) && $m[1] === $page));
    rsort($mine);
    foreach (array_slice($mine, KEEP_BACKUPS_PER_PAGE) as $old) unlink($old);
}

function list_backups(): array {
    $all = array_values(array_filter(array_map('basename', glob(backup_dir() . '/*.html') ?: []),
        fn($b) => preg_match(BACKUP_PATTERN, $b)));
    usort($all, fn($a, $b) => strcmp(substr($b, strpos($b, '--')), substr($a, strpos($a, '--'))));
    return $all;
}

/** Splits a backup file name into [page id, date]; null when it is not one of ours. */
function parse_backup(string $name): ?array {
    $name = basename($name);
    if (!preg_match(BACKUP_PATTERN, $name, $m) || !isset(PAGE_DEFS[$m[1]])) return null;
    return [$m[1], $m[2]];
}

function write_page(string $page, string $html): void {
    $file = page_file($page);
    $tmp = $file . '.tmp';
    file_put_contents($tmp, $html, LOCK_EX);
    rename($tmp, $file);
}

// --- A copy of every edit, as key -> html, outside the website. ---
// build.py applies these files over its own text, so a rebuild never wipes an edit.
// Format: {"index-3": "<html>", "@attrs": {"index-5": {"href": "/x/"}}, "@base": {"index-3": "<sha1 of tag|original html>"}}

const EDIT_ATTRS = ['href', 'src', 'alt'];

function element_keys(string $html): array {
    preg_match_all('/\sdata-e="([a-z0-9-]+)"/', $html, $m);
    return array_values(array_unique($m[1]));
}

function element_state(string $html, string $key): ?array {
    $el = find_element($html, 'data-e', $key);
    if (!$el) return null;
    $state = ['html' => $el['inner'] === null ? null : substr($html, $el['inner'], $el['innerEnd'] - $el['inner']), 'attrs' => []];
    $state['base'] = sha1($el['tag'] . '|' . ($state['html'] ?? ''));
    $tag = substr($html, $el['open'], $el['openEnd'] - $el['open']);
    foreach (EDIT_ATTRS as $a) {
        if (preg_match('/\s' . $a . '="([^"]*)"/', $tag, $mm)) $state['attrs'][$a] = html_entity_decode($mm[1], ENT_QUOTES, 'UTF-8');
    }
    return $state;
}

/** Records what differs between two versions of a page, merged into private/edits/<page>.json. */
function record_edits(string $page, string $old, string $new): void {
    $file = edits_dir() . '/' . $page . '.json';
    $edits = json_decode((string)@file_get_contents($file), true);
    if (!is_array($edits)) $edits = [];
    foreach (element_keys($new) as $key) {
        if (!valid_key($page, $key)) continue;
        $a = element_state($old, $key);
        $b = element_state($new, $key);
        if (!$b) continue;
        $changed = !$a || $a['html'] !== $b['html'] || $a['attrs'] !== $b['attrs'];
        // Fingerprint of the part as the build made it (first edit only): a rebuild whose page no
        // longer has the same part under this key will skip the edit instead of misplacing it.
        if ($a && $changed && !isset($edits['@base'][$key])) $edits['@base'][$key] = $a['base'];
        if ($b['html'] !== null && (!$a || $a['html'] !== $b['html'])) $edits[$key] = $b['html'];
        foreach ($b['attrs'] as $name => $value) {
            if (!$a || ($a['attrs'][$name] ?? null) !== $value) $edits['@attrs'][$key][$name] = $value;
        }
    }
    $tmp = $file . '.tmp';
    file_put_contents($tmp, json_encode($edits, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT), LOCK_EX);
    rename($tmp, $file);
    chmod($file, 0600);
}

/** Replaces the page with a stored version; the page it replaces is kept in History too. */
function restore_backup(string $name): ?string {
    $p = parse_backup($name);
    if (!$p || !is_file(backup_dir() . '/' . basename($name))) return null;
    $old = file_get_contents(page_file($p[0]));
    $new = file_get_contents(backup_dir() . '/' . basename($name));
    backup_page($p[0]);
    write_page($p[0], $new);
    record_edits($p[0], $old, $new);
    return $p[0];
}

// --- Pictures ---

/** True when $dir/$file resolves inside the site folder. */
function inside_site(string $path): bool {
    $real = realpath($path);
    $root = realpath(SITE_DIR);
    return $real !== false && $root !== false && strpos($real, $root . DIRECTORY_SEPARATOR) === 0;
}

/** A picture address that may be written into a page: /img/uploads/<name>, and the file exists. */
function safe_image_src(string $src): bool {
    return (bool)preg_match('#^/img/uploads/[a-z0-9._-]+\.(jpg|png|webp|gif)$#i', $src)
        && is_file(UPLOAD_DIR . '/' . basename($src)) && inside_site(UPLOAD_DIR . '/' . basename($src));
}

/**
 * Checks and redraws an uploaded picture (web size, nothing hidden in the file survives).
 * Returns ['image' => GdImage, 'ext' => 'jpg'|'png', 'width' => int, 'height' => int] or ['error' => text].
 */
function read_uploaded_image(array $f): array {
    if (($f['error'] ?? UPLOAD_ERR_NO_FILE) !== UPLOAD_ERR_OK) return ['error' => 'The upload did not arrive. Pictures can be up to 15 MB.'];
    if ($f['size'] > MAX_UPLOAD_BYTES) return ['error' => 'That picture is larger than 15 MB.'];
    $info = @getimagesize($f['tmp_name']);
    $readers = [IMAGETYPE_JPEG => 'imagecreatefromjpeg', IMAGETYPE_PNG => 'imagecreatefrompng',
        IMAGETYPE_WEBP => 'imagecreatefromwebp', IMAGETYPE_GIF => 'imagecreatefromgif'];
    if (!$info || !isset($readers[$info[2]]) || !function_exists($readers[$info[2]])) return ['error' => 'Use a JPG, PNG, WebP or GIF picture.'];
    if ($info[0] * $info[1] > 40_000_000) return ['error' => 'That picture has too many pixels. Use one under 40 megapixels.'];
    $im = @$readers[$info[2]]($f['tmp_name']);
    if (!$im) return ['error' => 'That picture could not be read.'];
    if ($info[2] === IMAGETYPE_JPEG && function_exists('exif_read_data')) {
        $o = @exif_read_data($f['tmp_name'])['Orientation'] ?? 1;
        if ($o === 3) $im = imagerotate($im, 180, 0);
        if ($o === 6) $im = imagerotate($im, -90, 0);
        if ($o === 8) $im = imagerotate($im, 90, 0);
    }
    return ['image' => $im, 'ext' => $info[2] === IMAGETYPE_JPEG ? 'jpg' : 'png', 'width' => imagesx($im), 'height' => imagesy($im)];
}

function resample(GdImage $src, int $dw, int $dh, int $sx, int $sy, int $sw, int $sh, bool $alpha): GdImage {
    $out = imagecreatetruecolor($dw, $dh);
    if ($alpha) { imagealphablending($out, false); imagesavealpha($out, true); }
    imagecopyresampled($out, $src, 0, 0, $sx, $sy, $dw, $dh, $sw, $sh);
    return $out;
}

/** Saves a page picture, at most MAX_IMAGE_SIDE on its longest side. Returns the address to use. */
function save_page_image(array $img): string {
    if (!is_dir(UPLOAD_DIR)) mkdir(UPLOAD_DIR, 0755, true);
    $scale = min(1, MAX_IMAGE_SIDE / max($img['width'], $img['height']));
    $nw = max(1, (int)round($img['width'] * $scale));
    $nh = max(1, (int)round($img['height'] * $scale));
    $alpha = $img['ext'] === 'png';
    $out = resample($img['image'], $nw, $nh, 0, 0, $img['width'], $img['height'], $alpha);
    $name = date('Ymd') . '-' . bin2hex(random_bytes(5)) . '.' . $img['ext'];
    $path = UPLOAD_DIR . '/' . $name;
    $ok = $alpha ? imagepng($out, $path, 7) : imagejpeg($out, $path, 82);
    if (!$ok) throw new RuntimeException('The picture could not be saved on the server.');
    chmod($path, 0644);
    return '/img/uploads/' . $name;
}

/** The share picture (shown when the site is linked on social media): 1200 x 630, cropped to fit. */
function save_share_image(array $img): void {
    if ($img['width'] < 600 || $img['height'] < 315) throw new RuntimeException('Too small. The share picture needs at least 600 x 315 pixels (1200 x 630 is best).');
    $ratio = 1200 / 630;
    $sw = $img['width']; $sh = $img['height'];
    if ($sw / $sh > $ratio) { $cw = (int)round($sh * $ratio); $cx = intdiv($sw - $cw, 2); $cy = 0; $ch = $sh; }
    else { $cw = $sw; $ch = (int)round($sw / $ratio); $cx = 0; $cy = intdiv($sh - $ch, 2); }
    $out = resample($img['image'], 1200, 630, $cx, $cy, $cw, $ch, false);
    $target = SITE_DIR . '/og.png';
    if (is_file($target)) copy($target, data_dir() . '/og-previous.png');
    $tmp = $target . '.tmp';
    if (!imagepng($out, $tmp, 7)) throw new RuntimeException('The picture could not be saved on the server.');
    chmod($tmp, 0644);
    rename($tmp, $target);
}

/** Applies a save request to a page's html. Returns the new html; throws for anything not allowed. */
function apply_save(string $page, string $html, array $in): string {
    foreach (($in['texts'] ?? []) as $key => $value) {
        if (!valid_key($page, (string)$key) || !is_string($value)) continue;
        $el = find_element($html, 'data-e', (string)$key);
        if (!$el || $el['inner'] === null) continue;
        $html = set_inner($html, 'data-e', (string)$key, clean_html($value, false));
    }
    foreach (($in['links'] ?? []) as $key => $href) {
        if (!valid_key($page, (string)$key) || !is_string($href) || !safe_url($href)) continue;
        $el = find_element($html, 'data-e', (string)$key);
        if (!$el || $el['tag'] !== 'a') continue;
        $html = set_attr($html, (string)$key, 'href', trim($href));
    }
    foreach (($in['images'] ?? []) as $key => $img) {
        if (!valid_key($page, (string)$key) || !is_array($img)) continue;
        $el = find_element($html, 'data-e', (string)$key);
        if (!$el || $el['tag'] !== 'img') continue;
        $src = (string)($img['src'] ?? '');
        if ($src !== '' && safe_image_src($src)) $html = set_attr($html, (string)$key, 'src', $src);
        if (isset($img['alt']) && is_string($img['alt'])) $html = set_attr($html, (string)$key, 'alt', trim(strip_tags($img['alt'])));
    }
    return $html;
}
