<?php
// Receives the editor's saves and picture uploads.
declare(strict_types=1);
require __DIR__ . '/lib.php';

header('Content-Type: application/json');
function reply(array $data, int $code = 200): never {
    http_response_code($code);
    echo json_encode($data);
    exit;
}

if (!logged_in()) reply(['error' => 'You are logged out. Log in again in another tab, then save.'], 401);
$_SESSION['expires'] = time() + 8 * 3600;
if ($_SERVER['REQUEST_METHOD'] !== 'POST') reply(['error' => 'Use POST'], 405);
check_csrf();

$action = $_GET['action'] ?? '';

if ($action === 'upload') {
    $f = $_FILES['image'] ?? null;
    if (!$f || $f['error'] !== UPLOAD_ERR_OK) reply(['error' => 'The upload did not arrive. Pictures can be up to 15 MB.'], 400);
    if ($f['size'] > MAX_UPLOAD_BYTES) reply(['error' => 'That picture is larger than 15 MB.'], 400);
    $info = @getimagesize($f['tmp_name']);
    $types = [IMAGETYPE_JPEG => 'jpg', IMAGETYPE_PNG => 'png', IMAGETYPE_WEBP => 'webp', IMAGETYPE_GIF => 'gif'];
    if (!$info || !isset($types[$info[2]])) reply(['error' => 'Use a JPG, PNG, WebP or GIF picture.'], 400);

    if (!is_dir(UPLOAD_DIR)) mkdir(UPLOAD_DIR, 0755, true);
    $reader = [IMAGETYPE_JPEG => 'imagecreatefromjpeg', IMAGETYPE_PNG => 'imagecreatefrompng',
        IMAGETYPE_WEBP => 'imagecreatefromwebp', IMAGETYPE_GIF => 'imagecreatefromgif'][$info[2]];
    if (!function_exists($reader) || !function_exists('imagecreatetruecolor')) {
        // This server cannot redraw this kind of picture: keep the checked file as it is.
        $name = date('Ymd') . '-' . bin2hex(random_bytes(5)) . '.' . $types[$info[2]];
        if (!move_uploaded_file($f['tmp_name'], UPLOAD_DIR . '/' . $name)) reply(['error' => 'The picture could not be saved on the server.'], 500);
        chmod(UPLOAD_DIR . '/' . $name, 0644);
        reply(['src' => 'img/uploads/' . $name, 'width' => $info[0], 'height' => $info[1]]);
    }

    // Re-draw the picture: it becomes web-sized and loses anything hidden in the file.
    $src = match ($info[2]) {
        IMAGETYPE_JPEG => imagecreatefromjpeg($f['tmp_name']),
        IMAGETYPE_PNG => imagecreatefrompng($f['tmp_name']),
        IMAGETYPE_WEBP => imagecreatefromwebp($f['tmp_name']),
        IMAGETYPE_GIF => imagecreatefromgif($f['tmp_name']),
    };
    if (!$src) reply(['error' => 'That picture could not be read.'], 400);
    if ($info[2] === IMAGETYPE_JPEG && function_exists('exif_read_data')) {
        $o = @exif_read_data($f['tmp_name'])['Orientation'] ?? 1;
        if ($o === 3) $src = imagerotate($src, 180, 0);
        if ($o === 6) $src = imagerotate($src, -90, 0);
        if ($o === 8) $src = imagerotate($src, 90, 0);
    }
    $trimmed = false;
    if ($frame = white_frame($src)) {
        $src = imagecrop($src, $frame);
        $trimmed = true;
    }
    $w = imagesx($src);
    $hgt = imagesy($src);
    $scale = min(1, MAX_IMAGE_SIDE / max($w, $hgt));
    $nw = (int)round($w * $scale);
    $nh = (int)round($hgt * $scale);
    $out = imagecreatetruecolor($nw, $nh);
    $keepAlpha = $info[2] !== IMAGETYPE_JPEG;
    if ($keepAlpha) {
        imagealphablending($out, false);
        imagesavealpha($out, true);
    }
    imagecopyresampled($out, $src, 0, 0, 0, 0, $nw, $nh, $w, $hgt);
    $name = date('Ymd') . '-' . bin2hex(random_bytes(5)) . ($keepAlpha ? '.png' : '.jpg');
    $ok = $keepAlpha ? imagepng($out, UPLOAD_DIR . '/' . $name, 7) : imagejpeg($out, UPLOAD_DIR . '/' . $name, 82);
    if (!$ok) reply(['error' => 'The picture could not be saved on the server.'], 500);
    reply(['src' => 'img/uploads/' . $name, 'width' => $nw, 'height' => $nh, 'trimmed' => $trimmed]);
}

if ($action === 'save') {
    $in = json_decode((string)file_get_contents('php://input'), true);
    if (!is_array($in)) reply(['error' => 'Nothing to save.'], 400);
    $page = (string)($in['page'] ?? '');
    if (!isset(PAGES[$page])) reply(['error' => 'Unknown page.'], 400);

    $file = page_file($page);
    $html = file_get_contents($file);
    if (($in['version'] ?? '') !== md5($html)) {
        reply(['error' => 'This page was changed somewhere else since you opened it. Copy your new text, reload, and save again.'], 409);
    }
    $id = '/^' . preg_quote($page, '/') . '-l?\d+$/';
    try {
        foreach (($in['texts'] ?? []) as $key => $value) {
            if (!preg_match($id, (string)$key)) continue;
            $html = set_inner($html, 'data-e', (string)$key, clean_html((string)$value, false));
        }
        foreach (($in['lists'] ?? []) as $key => $value) {
            if (!preg_match($id, (string)$key)) continue;
            $html = set_inner($html, 'data-list', (string)$key, "\n" . trim(clean_html((string)$value, true)) . "\n");
        }
        foreach (($in['links'] ?? []) as $key => $href) {
            if (!preg_match($id, (string)$key) || !safe_url((string)$href)) continue;
            $html = set_attr($html, (string)$key, 'href', trim((string)$href));
        }
        foreach (($in['images'] ?? []) as $key => $img) {
            if (!preg_match($id, (string)$key) || !is_array($img)) continue;
            $src = (string)($img['src'] ?? '');
            if ($src !== '' && preg_match('#^img/[a-z0-9/_.-]+\.(jpg|jpeg|png|webp|gif)$#i', $src) && is_file(SITE_DIR . '/' . $src)) {
                $html = set_attr($html, (string)$key, 'src', $src);
            }
            if (isset($img['alt'])) $html = set_attr($html, (string)$key, 'alt', trim(strip_tags((string)$img['alt'])));
        }
        foreach (($in['embeds'] ?? []) as $key => $url) {
            if (!preg_match($id, (string)$key)) continue;
            $player = soundcloud_player((string)$url);
            if (!$player) reply(['error' => 'Use a SoundCloud link that starts with https://soundcloud.com/'], 400);
            $html = set_attr($html, (string)$key, 'src', $player);
        }
    } catch (Throwable $e) {
        reply(['error' => 'Could not save: ' . $e->getMessage()], 400);
    }

    backup_page($page);
    write_page($page, $html);
    reply(['ok' => true, 'version' => md5($html)]);
}

reply(['error' => 'Unknown action'], 400);
