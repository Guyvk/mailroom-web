<?php
// Shows a page of the site with the editor on top of it.
declare(strict_types=1);
require __DIR__ . '/lib.php';
require_login();

$page = (string)($_GET['p'] ?? 'index');
if (!isset(PAGES[$page])) { http_response_code(404); exit('Unknown page'); }

$html = file_get_contents(page_file($page));
$base = rtrim(dirname(dirname($_SERVER['SCRIPT_NAME'])), '/') . '/';
$settings = json_encode([
    'page' => $page,
    'pages' => PAGES,
    'csrf' => $_SESSION['csrf'],
    'api' => 'api.php',
    'version' => md5($html),
]);
$v = filemtime(__DIR__ . '/editor.js') . filemtime(__DIR__ . '/editor.css');
$inject = '<base href="' . h($base) . '">';
$tail = '<link rel="stylesheet" href="edit/editor.css?v=' . $v . '">'
    . '<script>window.SITE_EDITOR=' . $settings . ';</script>'
    . '<script src="edit/editor.js?v=' . $v . '"></script>';

$html = preg_replace('/<head>/i', '<head>' . $inject . '<meta name="robots" content="noindex">', $html, 1);
$html = preg_replace('/<\/body>/i', $tail . '</body>', $html, 1);
header('Cache-Control: no-store');
echo $html;
