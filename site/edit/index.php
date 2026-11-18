<?php
// The editor's front door: first-time setup, logging in, and the overview with history.
declare(strict_types=1);
require __DIR__ . '/lib.php';
start_session();

$config = load_config();
$error = '';
$notice = '';
$action = $_POST['action'] ?? '';

// First time: choose a password, proven with the one-time setup code.
if (!$config) {
    $setupFile = __DIR__ . '/setup-code.php';
    if ($action === 'setup') {
        check_csrf();
        $codeHash = is_file($setupFile) ? (require $setupFile) : '';
        $pw = (string)($_POST['password'] ?? '');
        attempt_lock();
        if (too_many_attempts()) {
            $error = 'Too many wrong codes. Wait 15 minutes and try again.';
        } elseif (!$codeHash || !hash_equals($codeHash, hash('sha256', trim((string)($_POST['code'] ?? ''))))) {
            record_failed_attempt();
            $error = 'That setup code is not right.';
        } elseif (strlen($pw) < 10) {
            $error = 'Choose a password of at least 10 characters.';
        } elseif ($pw !== ($_POST['password2'] ?? '')) {
            $error = 'The two passwords are not the same.';
        } else {
            save_config(['password' => password_hash($pw, PASSWORD_DEFAULT), 'created' => date('c')]);
            @unlink($setupFile);
            session_regenerate_id(true);
            $_SESSION['user'] = 'owner';
            $_SESSION['expires'] = time() + SESSION_SECONDS;
            header('Location: ./');
            exit;
        }
    }
}

if ($config && $action === 'login') {
    check_csrf();
    attempt_lock();
    if (too_many_attempts()) {
        $error = 'Too many wrong passwords. Wait 15 minutes and try again.';
    } elseif (record_failed_attempt() === null && password_verify((string)($_POST['password'] ?? ''), $config['password'])) {
        clear_attempts();
        session_regenerate_id(true);
        $_SESSION['user'] = 'owner';
        $_SESSION['expires'] = time() + SESSION_SECONDS;
        header('Location: ./');
        exit;
    } else {
        usleep(800000);
        $error = 'Wrong password.';
    }
}

if ($action === 'logout') {
    check_csrf();
    $_SESSION = [];
    session_destroy();
    header('Location: ./');
    exit;
}

if (logged_in() && $action === 'share') {
    check_csrf();
    $img = read_uploaded_image($_FILES['image'] ?? []);
    if (isset($img['error'])) {
        $error = $img['error'];
    } else {
        try { save_share_image($img); $notice = 'Share picture replaced. Sites that already showed the old one may keep it for a while.'; }
        catch (Throwable $e) { $error = $e->getMessage(); }
    }
}

if (logged_in() && $action === 'restore') {
    check_csrf();
    $name = basename((string)($_POST['backup'] ?? ''));
    if ($restored = restore_backup($name)) {
        $notice = 'Restored ' . PAGES[$restored] . ' to the version of ' . backup_label($name) . '. The version before that is kept in the history too.';
    } else {
        $error = 'That version was not found.';
    }
}

if (logged_in() && $action === 'password') {
    check_csrf();
    $pw = (string)($_POST['password'] ?? '');
    if (!password_verify((string)($_POST['current'] ?? ''), $config['password'])) {
        $error = 'Your current password is not right.';
    } elseif (strlen($pw) < 10 || $pw !== ($_POST['password2'] ?? '')) {
        $error = 'The new password needs 10 characters or more, typed the same twice.';
    } else {
        $config['password'] = password_hash($pw, PASSWORD_DEFAULT);
        save_config($config);
        $notice = 'Password changed.';
    }
}

function backup_label(string $name): string {
    [$page, $date, $time] = explode('--', substr($name, 0, -5));
    return date('j M Y, H:i', strtotime($date . ' ' . str_replace('-', ':', $time)));
}

$csrf = $_SESSION['csrf'];
?>
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Site editor</title>
<link rel="stylesheet" href="editor.css">
</head>
<body class="ed-home">
<main class="ed-card">
  <h1>Site editor</h1>

  <?php if ($error): ?><p class="ed-msg ed-bad"><?= h($error) ?></p><?php endif; ?>
  <?php if ($notice): ?><p class="ed-msg ed-good"><?= h($notice) ?></p><?php endif; ?>

  <?php if (!$config): ?>
    <p>Welcome. Choose the password you will use to edit the site. You need the one-time setup code once.</p>
    <form method="post">
      <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
      <input type="hidden" name="action" value="setup">
      <label>Setup code<input name="code" autocomplete="off" required></label>
      <label>New password (10 characters or more)<input type="password" name="password" autocomplete="new-password" required minlength="10"></label>
      <label>Same password again<input type="password" name="password2" autocomplete="new-password" required minlength="10"></label>
      <button>Save and start editing</button>
    </form>

  <?php elseif (!logged_in()): ?>
    <form method="post">
      <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
      <input type="hidden" name="action" value="login">
      <label>Password<input type="password" name="password" autocomplete="current-password" required autofocus></label>
      <button>Log in</button>
    </form>

  <?php else: $_SESSION['expires'] = time() + SESSION_SECONDS; ?>
    <h2>Edit a page</h2>
    <ul class="ed-pages">
      <?php foreach (PAGES as $key => $label): ?>
        <li><a class="ed-btn" href="page.php?p=<?= h($key) ?>">Edit <?= h($label) ?></a> <a href="<?= h(PAGE_DEFS[$key][2]) ?>" target="_blank" rel="noopener">view</a></li>
      <?php endforeach; ?>
    </ul>

    <h2>Share picture</h2>
    <p class="ed-muted">The picture shown when someone shares the site in a message or on social media. Best 1200 x 630 pixels; other sizes are cropped to fit.</p>
    <form id="share" method="post" enctype="multipart/form-data">
      <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
      <input type="hidden" name="action" value="share">
      <img src="/og.png?<?= (int)@filemtime(SITE_DIR . '/og.png') ?>" alt="Current share picture" class="ed-share">
      <label>New picture<input type="file" name="image" accept="image/jpeg,image/png,image/webp,image/gif" required></label>
      <button>Replace share picture</button>
    </form>

    <h2>History</h2>
    <p class="ed-muted">Every save keeps the version before it. Restoring also keeps the current one, so nothing is lost.</p>
    <?php $backups = list_backups(); ?>
    <?php if (!$backups): ?><p class="ed-muted">No saved versions yet.</p><?php endif; ?>
    <table class="ed-history">
      <?php foreach (array_slice($backups, 0, 100) as $b): $p = explode('--', $b)[0]; ?>
        <tr>
          <td><?= h(PAGES[$p] ?? $p) ?></td>
          <td><?= h(backup_label($b)) ?></td>
          <td>
            <form method="post">
              <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
              <input type="hidden" name="action" value="restore">
              <input type="hidden" name="backup" value="<?= h($b) ?>">
              <button class="ed-link">Restore</button>
            </form>
          </td>
        </tr>
      <?php endforeach; ?>
    </table>

    <details>
      <summary>Change password</summary>
      <form method="post">
        <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
        <input type="hidden" name="action" value="password">
        <label>Current password<input type="password" name="current" autocomplete="current-password" required></label>
        <label>New password<input type="password" name="password" autocomplete="new-password" required minlength="10"></label>
        <label>Same new password again<input type="password" name="password2" autocomplete="new-password" required minlength="10"></label>
        <button>Change password</button>
      </form>
    </details>

    <form method="post" class="ed-logout">
      <input type="hidden" name="csrf" value="<?= h($csrf) ?>">
      <input type="hidden" name="action" value="logout">
      <button class="ed-link">Log out</button>
    </form>
  <?php endif; ?>
</main>
</body>
</html>
