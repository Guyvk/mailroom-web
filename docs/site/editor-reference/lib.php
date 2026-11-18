<?php
// The site editor: shared settings, login, and the code that writes changes into the pages.

declare(strict_types=1);

const PAGES = ['index' => 'Home', 'about' => 'About', 'music' => 'Music', 'pressrounds' => 'PressRounds'];
define('SITE_DIR', dirname(__DIR__));
const UPLOAD_DIR = SITE_DIR . '/img/uploads';
const MAX_BACKUPS = 40;
const MAX_UPLOAD_BYTES = 15 * 1024 * 1024;
const MAX_IMAGE_SIDE = 2000;

// Private files (password, backups) live outside the website when the host has a
// "private" folder next to public_html, as Hestia does. Otherwise in edit/data,
// which edit/data/.htaccess closes to visitors.
function data_dir(): string {
    $private = dirname(SITE_DIR) . '/private';
    $dir = (is_dir($private) && is_writable($private)) ? $private . '/site-editor' : __DIR__ . '/data';
    if (!is_dir($dir)) mkdir($dir, 0700, true);
    return $dir;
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
        'lifetime' => 0, 'path' => dirname($_SERVER['SCRIPT_NAME']) . '/',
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
    $_SESSION['expires'] = time() + 8 * 3600;
}

function check_csrf(): void {
    start_session();
    $sent = $_SERVER['HTTP_X_CSRF'] ?? ($_POST['csrf'] ?? '');
    if (!is_string($sent) || !hash_equals($_SESSION['csrf'], $sent)) {
        http_response_code(403);
        exit('Session expired. Reload the page and try again.');
    }
}

function h(string $s): string { return htmlspecialchars($s, ENT_QUOTES, 'UTF-8'); }

// --- Login attempts: after 5 wrong passwords in 15 minutes, wait 15 minutes. ---

function attempts_file(): string { return data_dir() . '/attempts.json'; }

function too_many_attempts(): bool {
    $a = json_decode((string)@file_get_contents(attempts_file()), true) ?: [];
    $recent = array_filter($a, fn($t) => $t > time() - 900);
    return count($recent) >= 5;
}

function record_failed_attempt(): void {
    $a = json_decode((string)@file_get_contents(attempts_file()), true) ?: [];
    $a = array_values(array_filter($a, fn($t) => $t > time() - 900));
    $a[] = time();
    file_put_contents(attempts_file(), json_encode($a), LOCK_EX);
}

function clear_attempts(): void { @unlink(attempts_file()); }

// --- Pages ---

function page_file(string $page): string {
    if (!isset(PAGES[$page])) throw new InvalidArgumentException('Unknown page');
    return SITE_DIR . '/' . $page . '.html';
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
    $new = preg_match($re, $tagText)
        ? preg_replace($re, ' ' . $quoted, $tagText, 1)
        : preg_replace('/(\s*\/?>)$/', ' ' . $quoted . '$1', $tagText, 1);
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

/** Turns a SoundCloud page link into the address of its player. */
function soundcloud_player(string $url): ?string {
    $url = trim($url);
    if (!preg_match('#^https://(www\.|on\.|m\.)?soundcloud\.com/[^\s"<>]+$#', $url)) return null;
    $url = preg_replace('#\?.*$#', '', $url);
    return 'https://w.soundcloud.com/player/?url=' . rawurlencode($url)
        . '&color=%237cf68c&show_comments=false&show_reposts=false';
}

// --- Backups ---

function backup_dir(): string {
    $d = data_dir() . '/backups';
    if (!is_dir($d)) mkdir($d, 0700, true);
    return $d;
}

function backup_page(string $page): void {
    $name = $page . '--' . date('Y-m-d--H-i-s') . '.html';
    copy(page_file($page), backup_dir() . '/' . $name);
    $all = glob(backup_dir() . '/*.html');
    rsort($all);
    foreach (array_slice($all, MAX_BACKUPS) as $old) unlink($old);
}

function list_backups(): array {
    $all = array_map('basename', glob(backup_dir() . '/*.html') ?: []);
    usort($all, fn($a, $b) => strcmp(substr($b, strpos($b, '--')), substr($a, strpos($a, '--'))));
    return $all;
}

function write_page(string $page, string $html): void {
    $file = page_file($page);
    $tmp = $file . '.tmp';
    file_put_contents($tmp, $html, LOCK_EX);
    rename($tmp, $file);
}

// --- Pictures ---

// Film scans often come with a white frame (with rounded corners) around the photo.
// Returns the area inside such a frame, or null when there is none. A white band
// only counts as a frame when all four sides have one and none is wider than 8%,
// so pictures with a white background or a white sky are left alone.
function white_frame(GdImage $im): ?array {
    if (!imageistruecolor($im)) imagepalettetotruecolor($im);
    $w = imagesx($im);
    $h = imagesy($im);
    $white = function (int $x, int $y) use ($im): bool {
        $c = imagecolorat($im, $x, $y);
        if ((($c >> 24) & 0x7F) > 10) return false; // see-through, not white
        $r = ($c >> 16) & 0xFF; $g = ($c >> 8) & 0xFF; $b = $c & 0xFF;
        return min($r, $g, $b) >= 200 && max($r, $g, $b) - min($r, $g, $b) <= 30;
    };
    // A row or column is frame when nearly all of its middle half is white.
    $line = function (int $at, bool $row) use ($white, $w, $h): bool {
        $len = $row ? $w : $h;
        $hits = 0;
        for ($i = 0; $i < 100; $i++) {
            $p = intdiv($len, 4) + intdiv($i * intdiv($len, 2), 100);
            if ($row ? $white($p, $at) : $white($at, $p)) $hits++;
        }
        return $hits >= 90;
    };
    $maxH = (int)($h * 0.08);
    $maxW = (int)($w * 0.08);
    for ($top = 0; $top <= $maxH && $line($top, true); $top++);
    for ($bottom = 0; $bottom <= $maxH && $line($h - 1 - $bottom, true); $bottom++);
    for ($left = 0; $left <= $maxW && $line($left, false); $left++);
    for ($right = 0; $right <= $maxW && $line($w - 1 - $right, false); $right++);
    foreach ([$top, $bottom] as $s) if ($s < 2 || $s > $maxH) return null;
    foreach ([$left, $right] as $s) if ($s < 2 || $s > $maxW) return null;

    // Rounded corners: walk inwards along each corner's diagonal while it stays white.
    $x0 = $left; $y0 = $top; $x1 = $w - 1 - $right; $y1 = $h - 1 - $bottom;
    $limit = min($maxW, $maxH);
    $corner = 0;
    foreach ([[$x0, $y0, 1, 1], [$x1, $y0, -1, 1], [$x0, $y1, 1, -1], [$x1, $y1, -1, -1]] as [$x, $y, $dx, $dy]) {
        for ($d = 0; $d < $limit && $white($x + $d * $dx, $y + $d * $dy); $d++);
        $corner = max($corner, $d);
    }
    $in = $corner + 2; // and a little extra for the soft edge of the frame
    return ['x' => $x0 + $in, 'y' => $y0 + $in, 'width' => $x1 - $x0 + 1 - 2 * $in, 'height' => $y1 - $y0 + 1 - 2 * $in];
}
