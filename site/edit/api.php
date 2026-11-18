<?php
// Receives the editor's saves and picture uploads.
declare(strict_types=1);
require __DIR__ . '/lib.php';

header('Content-Type: application/json');
header('Cache-Control: no-store');
function reply(array $data, int $code = 200): never {
    http_response_code($code);
    echo json_encode($data);
    exit;
}

if (!logged_in()) reply(['error' => 'You are logged out. Log in again in another tab, then save.'], 401);
$_SESSION['expires'] = time() + SESSION_SECONDS;
if ($_SERVER['REQUEST_METHOD'] !== 'POST') reply(['error' => 'Use POST'], 405);
check_csrf(true);

$action = $_GET['action'] ?? '';

if ($action === 'upload') {
    $img = read_uploaded_image($_FILES['image'] ?? []);
    if (isset($img['error'])) reply(['error' => $img['error']], 400);
    try {
        $src = save_page_image($img);
    } catch (Throwable $e) {
        reply(['error' => $e->getMessage()], 500);
    }
    reply(['src' => $src]);
}

if ($action === 'share') {
    $img = read_uploaded_image($_FILES['image'] ?? []);
    if (isset($img['error'])) reply(['error' => $img['error']], 400);
    try {
        save_share_image($img);
    } catch (Throwable $e) {
        reply(['error' => $e->getMessage()], 400);
    }
    reply(['ok' => true]);
}

if ($action === 'save') {
    $in = json_decode((string)file_get_contents('php://input'), true);
    if (!is_array($in)) reply(['error' => 'Nothing to save.'], 400);
    $page = (string)($in['page'] ?? '');
    if (!valid_page_id($page)) reply(['error' => 'Unknown page.'], 400);

    $old = file_get_contents(page_file($page));
    if (($in['version'] ?? '') !== md5($old)) {
        reply(['error' => 'This page was changed somewhere else since you opened it. Copy your new text, reload, and save again.'], 409);
    }
    try {
        $new = apply_save($page, $old, $in);
    } catch (Throwable $e) {
        reply(['error' => 'Could not save: ' . $e->getMessage()], 400);
    }
    if ($new !== $old) {
        backup_page($page);
        write_page($page, $new);
        record_edits($page, $old, $new);
    }
    reply(['ok' => true, 'version' => md5($new)]);
}

reply(['error' => 'Unknown action'], 400);
