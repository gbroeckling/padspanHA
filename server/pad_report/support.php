<?php
// pad.traks.ca — the support posts the traks licence server held, for a browser signed in on index.php.
//
// The licence server (traks-license-server, license/index.php, step 13s) mails a support-form post to the team
// only while the form is under its caps (5 posts an hour from one address, 50 in 24 hours in all). Past a cap it
// keeps the post as one line of private/support-held.jsonl instead (at most 2 MB), and mails the owner once a UTC
// day with a link to this page. The line format is shared with that file and locked in: one JSON object per line,
// UTF-8,
//   {"v":1,"at":"2026-12-05T10:00:00Z","product":"traks","name":…,"email":…,"licence":…,"subject":…,"message":…}
// tests/fixtures/support_held_fixture.jsonl is the licence repo's own fixture of it.
//
// Newest first, the fields this page knows, as text only: every value goes out through h() (htmlspecialchars),
// there is no script, and the CSP allows none. Other fields are ignored; a line that isn't a JSON object shows as
// "unreadable line". Each post has a Reply link: mailto: only, for a plain address only, every part encoded.
// Read-only: nothing here writes the file. Signed in only (pad_ok, which only this site's index.php sets), not
// stored, not indexed.

session_name('padspan_report');
session_start(['read_and_close' => true]);
header('Content-Type: text/html; charset=UTF-8');
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex, nofollow');
header('X-Frame-Options: DENY');
header('Referrer-Policy: no-referrer');
header("Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'");
if (empty($_SESSION['pad_ok'])) {
    http_response_code(403);
    echo '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex,nofollow"><title>Signed out</title>'
        . '<p>Signed out. <a href="/">Sign in</a>, then open Held support posts.</p>';
    exit;
}

$FILE = __DIR__ . '/../../private/support-held.jsonl';
$SHOWN = array('at' => 'Time', 'product' => 'Product', 'name' => 'Name', 'email' => 'Email', 'licence' => 'Licence', 'subject' => 'Subject');

function h($v) { return htmlspecialchars((string)$v, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'); }
function field($post, $k) { $v = $post[$k] ?? ''; return is_scalar($v) ? (string)$v : ''; }
// The Reply link: a plain address only (the licence server takes no other), mailto: and nothing else.
function reply_href($email, $subject) {
    if (!preg_match('/\A([A-Za-z0-9._+\-]+)@([A-Za-z0-9.\-]+)\z/', $email, $m)) return '';
    return 'mailto:' . rawurlencode($m[1]) . '@' . rawurlencode($m[2])
        . '?subject=' . rawurlencode('Re: ' . ($subject !== '' ? $subject : 'your support request'));
}

$state = 'none';       // none | unreadable | list
$posts = array();      // newest first: array(line number, the post's fields, or null for an unreadable line)
if (is_file($FILE)) {
    $raw = @file_get_contents($FILE);
    if ($raw === false) {
        $state = 'unreadable';
    } else {
        foreach (explode("\n", $raw) as $i => $line) {
            if (trim($line) === '') continue;
            $o = json_decode($line);
            $posts[] = array($i + 1, is_object($o) ? (array)$o : null);
        }
        $posts = array_reverse($posts);
        if ($posts) $state = 'list';
    }
}
$bad = count(array_filter($posts, function ($p) { return $p[1] === null; }));
$good = count($posts) - $bad;
?><!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>Held support posts · PadSpan Install Base</title>
<link rel="icon" href="favicon.png">
<style>
  body{margin:0;padding:16px;background:#0a150e;color:#e2e8f0;font:14px/1.5 Inter,system-ui,Arial,sans-serif}
  .wrap{max-width:960px;margin:0 auto}
  .top{display:flex;gap:14px;justify-content:flex-end;font-size:12.5px}
  .top a{color:rgba(226,240,232,.6);text-decoration:none}.top a:hover{color:#e8f0ea;text-decoration:underline}
  h1{margin:6px 0 4px;font-size:24px;font-weight:800}
  .cap{color:#94a3b8;font-size:13px;margin:0 0 14px}
  .none{color:#94a3b8;font-size:15px}
  .post{border:1px solid #1b3526;border-radius:12px;background:#0f1a12;padding:12px 14px;margin:0 0 12px}
  .post dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 12px;margin:0 0 8px}
  .post dt{color:#45a878;font:600 11px/1.9 ui-monospace,Consolas,monospace;letter-spacing:.08em;text-transform:uppercase}
  .post dd{margin:0;overflow-wrap:anywhere}
  .msg{white-space:pre-wrap;overflow-wrap:anywhere;margin:0 0 10px;padding:10px 12px;border-radius:8px;background:#0a150e;font:13px/1.5 ui-monospace,Consolas,monospace}
  .reply{display:inline-block;padding:6px 12px;border-radius:8px;border:1px solid #45a878;background:#183a27;color:#e8f0ea;font-weight:700;text-decoration:none}
  .noreply{color:#94a3b8;font-size:12.5px}
  .bad{color:#fbbf24}
</style>
</head>
<body>
<div class="wrap">
<div class="top"><a href="/">Install Base</a><a href="/?logout=1">Sign out</a></div>
<h1>Held support posts</h1>
<p class="cap">Support-form posts past the form's cap (5 an hour from one address, 50 a day in all): kept here, not mailed. Newest first. Read-only.</p>
<?php if ($state === 'unreadable'): ?>
<p class="none">The held file is there but can't be read.</p>
<?php elseif ($state === 'none'): ?>
<p class="none">none</p>
<?php else: ?>
<p class="cap"><?= h($good) ?> held post<?= h($good === 1 ? '' : 's') ?><?= h($bad ? ', ' . $bad . ' unreadable line' . ($bad === 1 ? '' : 's') : '') ?></p>
<?php foreach ($posts as $p): list($n, $post) = $p; ?>
<?php if ($post === null): ?>
<article class="post"><p class="bad">Line <?= h($n) ?>: unreadable line</p></article>
<?php else: $href = reply_href(field($post, 'email'), field($post, 'subject')); ?>
<article class="post">
  <dl>
<?php foreach ($SHOWN as $k => $label): ?>
    <dt><?= h($label) ?></dt><dd><?= h(field($post, $k) !== '' ? field($post, $k) : '–') ?></dd>
<?php endforeach; ?>
  </dl>
  <pre class="msg"><?= h(field($post, 'message')) ?></pre>
<?php if ($href !== ''): ?>
  <a class="reply" href="<?= h($href) ?>">Reply</a>
<?php else: ?>
  <span class="noreply">No reply address</span>
<?php endif; ?>
</article>
<?php endif; ?>
<?php endforeach; ?>
<?php endif; ?>
</div>
</body>
</html>
