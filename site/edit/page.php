<?php
// Shows a page of the site with the editor on top of it.
declare(strict_types=1);
require __DIR__ . '/lib.php';
require_login();

$page = (string)($_GET['p'] ?? 'index');
if (!valid_page_id($page)) { http_response_code(404); exit('Unknown page'); }

$html = file_get_contents(page_file($page));
$settings = json_encode([
    'page' => $page,
    'pages' => PAGES,
    'live' => PAGE_DEFS[$page][2],
    'csrf' => $_SESSION['csrf'],
    'api' => 'api.php',
    'version' => md5($html),
], JSON_HEX_TAG | JSON_HEX_AMP);
$v = filemtime(__DIR__ . '/editor.js') . filemtime(__DIR__ . '/editor.css');
// The site's pages use addresses from the site root ("/assets/..."); the editor lives in /edit/.
$inject = '<base href="/"><meta name="robots" content="noindex">';
$tail = '<link rel="stylesheet" href="/edit/editor.css?v=' . $v . '">'
    . '<script>window.SITE_EDITOR=' . $settings . ';</script>'
    . '<script src="/edit/editor.js?v=' . $v . '"></script>';

// The page's own robots tag says index: take it out, the editor view must not be indexed.
$html = preg_replace('/<meta name="robots" content="[^"]*">/i', '', $html, 1);
$html = preg_replace('/<head>/i', '<head>' . $inject, $html, 1);
$html = preg_replace('/<\/body>/i', $tail . '</body>', $html, 1);
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
echo $html;
