<?php
// PadSpan HA — "Become a tester" sign-ups.
// Deploy at https://padspan.traks.ca/api/tester.php beside telemetry.php.
//
// The one PadSpan endpoint that takes contact details, and it is kept apart
// from the anonymous usage report (telemetry.php) on purpose: its own file,
// its own directory, its own id. Nothing here reads or writes the report
// spool, and telemetry.php never reads anything here.
//
// WHAT IS KEPT, in private/padspan-testers/testers.json (outside the web
// root), one record per tester_id — a random UUID the person's own Home
// Assistant made, never the report's install id:
//   contact           email (required); github and name only if given
//   interests         what they would like to test, from $INTERESTS below
//   interests_other, notes, timezone      only if given
//   setup             the "About your setup" counts/versions they left ticked
//   version           their PadSpan version
//   link_install_id   ONLY if they ticked "Link my anonymous usage reports"
//   created, updated  when this server received it (UTC)
//   leave_terms       1 when the first sign-up came from a PadSpan that showed
//                     the early-leave terms (it sends leave_terms: 1); kept as
//                     it was by every update, so nobody moves between terms
//   signup_ref        with leave_terms only: a random reference this server
//                     made for the sign-up, given to the licence server with
//                     its tester key, so leaving shortens that key alone
//   grant             the licence server's number for the tester key this
//                     sign-up got (its issue answer), when one went out
//                     automatically; both kept as they were by every update
// WHY: to contact them about testing, and to know what they can test on.
// HOW LONG: until they press "Stop being a tester". That deletes the record
//   and appends only {tester_id, withdrawn_at} to withdrawals.log — enough to
//   show it was deleted, nothing that says who. An update replaces the whole
//   record, so whatever they untick or clear is gone too.
// LEAVING EARLY (the owner, 2026-12-06 and 2026-12-22), for a record with
//   leave_terms only: the licence server's tester_leave shortens the tester
//   key this sign-up got and no other (signup_ref and grant: a sign-up that
//   got no key of its own, such as one by an email that already held a tester
//   key, changes no key and is told nothing about one), counted from `created`
//   (2 weeks after leaving within 2 weeks of signing up, 90 days after within
//   2 months, from 2 months on no change). It is sent the reference, the grant,
//   `created` and when they left, never the email. The record is deleted first
//   whatever happens: it is their withdrawal. If the key could not be
//   shortened, the developer is told how to do it by hand (tester_note). One
//   withdrawn before its key went out is shortened as soon as the key is issued
//   (tester_key), from when they left (their line in withdrawals.log); one whose
//   key was held back for the developer tells him how to shorten it if he
//   issues it. leave_preview asks the same without changing anything, for the
//   panel's Stop confirm, only for a sign-up on these terms (an id with no such
//   record asks nothing and is not counted), at most $MAX_PREVIEWS_PER_DAY
//   times a UTC day for each (preview_allowed).
//   The panel is told only whether the key changes and, if it does, its new
//   end: never why not, nor any other date.
// FREE OFFERS IN A ROW: a sign-up whose email has had 2 free offers in a row
//   is kept and answered as any other (the answer never says what an email
//   has had); the licence server refuses its tester key and the developer is
//   told, as for every key that does not go out by itself.
// NEVER KEPT: the IP address, the user agent, any other request header, or
//   any key not listed above (unknown keys are dropped). Never shared or sold.
//   previews.json, leave_preview's counts, holds one UTC day's counts per
//   sign-up only, each under hash_hmac with a random key made for that day,
//   never a tester_id itself; the nightly self-check deletes it once that day is
//   over (a preview on a later day replaces it sooner).
//
// Refused with a clear error and not stored: free text that looks like a
// secret — a PadSpan licence key, a 32+ digit hex string, a JWT, a long
// token. Abuse guard: at most 500 records, at most 100 new sign-ups per UTC
// day. Only the person's own button presses ever send here; nothing retries.
//
// tests/test_tester.py ports these checks to Python (there is no PHP where
// the tests run) and holds the lists and patterns below equal to
// custom_components/padspan_ha/tester.py — change one, change the other.

// ISPConfig layout on padspan.traks.ca, as telemetry.php: this file lives at
// web/padspan/api/, so three levels up is the site root, whose private/ is
// outside the web root. server/pull_padspan_telemetry.sh pulls testers.json
// home read-only.
$DIR = __DIR__ . '/../../../private/padspan-testers';
$MAX = 4096;
$MAX_RECORDS = 30;              // 2026-10-16: no more than 30 testers for now (each gets two years of Pro)
$MAX_NEW_PER_DAY = 100;
$MAX_KEYS_PER_DAY = 5;           // automatic tester keys a day (tester_key below)
$MAX_PREVIEWS_PER_DAY = 20;      // leave_preview asks a UTC day, for one sign-up (preview_allowed below)

$INTERESTS = array('findmy', 'wled', 'floors', 'calibration', 'iphone_irk', 'bermuda', 'esphome_proxies', 'other');
$SETUP_KEYS = array('ha_version', 'padspan_version', 'edition', 'tier', 'scanners', 'floors', 'rooms',
                    'placed_lights', 'wled_devices', 'wled_outputs', 'findmy_on_air', 'integrations');
// Characters (not bytes), as the integration counts them.
$LIMITS = array('email' => 254, 'name' => 64, 'interests_other' => 80, 'notes' => 500, 'timezone' => 64);

$EMAIL_RX = '/^[A-Za-z0-9._%+\'-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}$/D';
$GITHUB_RX = '/^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$/D';
$TIMEZONE_RX = '#^[A-Za-z][A-Za-z0-9_+-]*(?:/[A-Za-z0-9_+-]+){0,2}$#D';
$UUID_RX = '/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/D';
$SECRETS = array(
    'a PadSpan licence key' => '/\b[Pp][Ss][Pp][Aa][Nn]-[A-Za-z0-9-]{8,}/',
    'a long hex string (a key or an IRK)' => '/\b[0-9A-Fa-f]{32,}\b/',
    'a login token' => '/\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/',
    'a long key or token' => '/(?=[A-Za-z0-9+=_]*[0-9])(?=[A-Za-z0-9+=_]*[A-Za-z])[A-Za-z0-9+=_]{40,}/',
);

function reply($code, $why = '', $error = '', $extra = array()) {
    http_response_code($code);
    $out = array('ok' => $code === 200);
    if ($why !== '') { $out['why'] = $why; }
    if ($error !== '') { $out['error'] = $error; }
    echo json_encode($out + $extra);
    exit;
}

function chars($s) {
    return preg_match_all('/./su', $s);
}

function secret_in($s, $secrets) {
    foreach ($secrets as $what => $rx) {
        if (preg_match($rx, $s)) { return $what; }
    }
    return '';
}

// A setup value: a count, a short version or word, or a small {word: count}
// table. Anything else is dropped, not stored.
function setup_value($v) {
    if (is_bool($v)) { return null; }
    if (is_int($v)) { return ($v >= 0 && $v <= 1000000) ? $v : null; }
    if (is_string($v)) { return preg_match('/^[A-Za-z0-9 ._+-]{1,32}$/D', $v) ? $v : null; }
    if (is_array($v)) {
        if (count($v) > 12) { return null; }
        $out = array();
        foreach ($v as $k => $n) {
            if (!is_string($k) || !preg_match('/^[a-z0-9_]{1,24}$/D', $k)) { return null; }
            if (!is_int($n) || $n < 0 || $n > 1000000) { return null; }
            $out[$k] = $n;
        }
        return $out ? $out : new stdClass();
    }
    return null;
}

// One read-change-write of testers.json under an exclusive lock. $mutate gets
// the list by reference and returns array(result, changed). A file that cannot
// be read as JSON is never overwritten, nor truncated for a list that could
// not be encoded: null, and nothing changes.
// $after, when given, runs once the changed list is in place and before the lock is let go (withdraw's line in
// withdrawals.log: there before anyone reads the list without the record).
function with_store($dir, $mutate, $after = null) {
    if (!is_dir($dir) && !@mkdir($dir, 0750, true)) { return null; }
    $file = $dir . '/testers.json';
    // The lock is its own file, and the list is replaced by a rename: a write
    // that fails partway leaves the old list whole instead of a truncated one
    // that every later request would refuse.
    $h = @fopen($dir . '/testers.lock', 'c');
    if (!$h) { return null; }
    if (!flock($h, LOCK_EX)) { fclose($h); return null; }
    $cur = is_file($file) ? @file_get_contents($file) : '';
    $db = json_decode(($cur === false || $cur === '') ? '{}' : $cur, true);
    if (!is_array($db)) { flock($h, LOCK_UN); fclose($h); return null; }
    if (!isset($db['testers']) || !is_array($db['testers'])) { $db['testers'] = array(); }
    if (!isset($db['guard']) || !is_array($db['guard'])) { $db['guard'] = array('day' => '', 'new' => 0); }
    list($result, $changed) = $mutate($db);
    if ($changed) {
        $out = $db;
        $out['schema'] = 1;
        if (!$out['testers']) { $out['testers'] = new stdClass(); }
        $json = json_encode($out, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT);
        $tmp = $file . '.tmp';
        if ($json === false || @file_put_contents($tmp, $json) !== strlen($json) || !@rename($tmp, $file)) {
            @unlink($tmp);
            flock($h, LOCK_UN); fclose($h); return null;
        }
        if ($after) { $after($result); }
    }
    flock($h, LOCK_UN);
    fclose($h);
    @chmod($file, 0640);
    return $result;
}

// A new tester gets their key at once: the panel promises testers two years
// of PadSpan Pro while the usage report stays on. The licence server issues
// it (plan 'tester', emailed to them by the licence server) after being asked
// what this email already holds, because this form is public:
//   - a tester or lifetime key already: nothing more (leaving and joining
//     again never adds more years);
//   - a paid Pro key: the developer decides by hand;
//   - nothing, a trial or Bright: the tester key, which upgrades it in place.
// At most $MAX_KEYS_PER_DAY automatic keys a day across everyone, so nobody
// can collect keys by script. Past that, or on any failure, the developer is
// emailed to decide by hand. The developer is told about every key sent.
// Never makes the sign-up fail. The admin secret is read from the licence
// server's private config at the moment it is needed, never copied anywhere.
function tester_note($subject, $body) {
    @mail('garry@bcmail.net', '[PadSpan] ' . $subject, $body,
        "From: PadSpan <hello@traks.ca>\r\nContent-Type: text/plain; charset=UTF-8", '-f hello@traks.ca');
}
function licence_call($action, $fields, $secret) {
    $ch = curl_init('https://traks.ca/license/?action=' . $action . '&product=padspan');
    curl_setopt_array($ch, array(CURLOPT_POST => 1, CURLOPT_RETURNTRANSFER => 1, CURLOPT_TIMEOUT => 8,
        CURLOPT_HTTPHEADER => array('X-Admin-Secret: ' . $secret), CURLOPT_POSTFIELDS => http_build_query($fields)));
    $out = curl_exec($ch);
    curl_close($ch);
    $d = is_string($out) ? json_decode(ltrim($out, "\xEF\xBB\xBF"), true) : null;
    return is_array($d) ? $d : null;
}
function licence_secret() {
    // Loaded the way the licence server loads it: private/license-config.php
    // since 2026-10-30 (license/index.php only requires it now), so any PHP form
    // of the constant works. The file's text, and index.php where it was before,
    // are the fallbacks. tester_selfcheck() below says each night if all fail.
    $cfg = __DIR__ . '/../../../private/license-config.php';
    if (!defined('ADMIN_SECRET') && is_readable($cfg)) {
        // In its own scope, its output dropped and any exception or syntax error in
        // it caught, so a stray byte or a typo there never reaches a reply or quotes
        // the secret (a fatal error still stops it; the nightly self-check says so).
        ob_start();
        try { (static function ($f) { include_once $f; })($cfg); } catch (\Throwable $e) { }
        ob_end_clean();
    }
    if (defined('ADMIN_SECRET') && is_string(constant('ADMIN_SECRET')) && constant('ADMIN_SECRET') !== '') {
        return constant('ADMIN_SECRET');
    }
    foreach (array($cfg, __DIR__ . '/../../license/index.php') as $f) {
        $src = @file_get_contents($f);
        if ($src && preg_match("/ADMIN_SECRET\s*=\s*'([^']+)'/", $src, $m)) { return $m[1]; }
    }
    return '';
}
// The list is full: switch the tester offer off in private/padspan-offers.json,
// the same switch pro_invites.py flips, so panels from 0.38.133 stop offering
// it (the update check's answer) and the developer hears about it. A place
// that opens later does not switch it back on: that is the developer's call.
function tester_offer_full($count) {
    $f = __DIR__ . '/../../../private/padspan-offers.json';
    $cur = json_decode((string)@file_get_contents($f), true);
    if (!is_array($cur)) { $cur = array(); }
    $was_on = !isset($cur['tester']) || $cur['tester'] !== false;
    $out = array('tester' => false, 'invite' => !(isset($cur['invite']) && $cur['invite'] === false));
    $tmp = $f . '.tmp';
    $ok = @file_put_contents($tmp, json_encode($out)) !== false && @rename($tmp, $f);
    if ($was_on) {
        tester_note('Tester list full: offer switched off',
            "The tester list reached $count, so the tester offer was switched " . ($ok ? 'off' : 'OFF FAILED - do it by hand') .
            ".
New sign-ups are refused politely until a place opens; the offer stays off until you switch it on:
" .
            "  sudo -u www-data python3 /var/www/clients/client1/web10/private/pro_invites.py offer tester on
");
    }
}

// $ref: the sign-up's signup_ref when it was made on the early-leave terms
// (else ''): the key is asked for with leave_terms=1 (its mail says them) and
// signup=$ref, and the grant number in the answer is kept on record $id. A
// key issued by hand for it takes the same two, so leaving can find it.
// $created: the record's `created`. A sign-up withdrawn while its key was going
// out (the reply goes first, so Stop can come before the key): withdraw found
// no key to shorten, so it is shortened here as soon as it is issued, counted
// from when they left (tester_left_at).
function tester_key($email, $dir, $max_per_day, $id = '', $ref = '', $created = '') {
    $terms = $ref !== '' ? ", leave_terms=1, signup=$ref" : '';
    $hand = "Issue it by hand if it should go (licence API, plan tester$terms).\n\n  email: $email\n";
    // The offer switched off in private/padspan-offers.json ({"tester": false}).
    $offers = json_decode((string)@file_get_contents(__DIR__ . '/../../../private/padspan-offers.json'), true);
    if (is_array($offers) && isset($offers['tester']) && $offers['tester'] === false) {
        tester_note('Tester signed up (offer off)', "A new tester signed up while the tester offer is switched off, so no key went out.\n" . $hand); return;
    }
    $secret = licence_secret();
    if ($secret === '') { tester_note('Tester key needs you', "A new tester signed up; the licence secret could not be read.\n" . $hand); return; }
    $look = licence_call('staff_lookup', array('email' => $email, 'secret' => $secret), $secret);
    if (!$look || empty($look['ok']) || !isset($look['licenses']) || !is_array($look['licenses'])) {
        tester_note('Tester key needs you', "A new tester signed up; the licence server did not answer the lookup.\n" . $hand); return;
    }
    foreach ($look['licenses'] as $l) {
        $plan = isset($l['plan']) ? (string)$l['plan'] : '';
        $live = empty($l['expired']);
        if ($plan === 'tester' || $plan === 'lifetime') {
            tester_note('Tester signed up (already keyed)', "A new tester signed up who already holds a $plan key, so nothing more was sent.\n\n  email: $email\n"); return;
        }
        if ($plan === 'pro' && $live) {
            tester_note('Tester key needs you', "A new tester signed up who already has a paid Pro key; no free tester time was added.\n" . $hand); return;
        }
    }
    // The daily cap, counted only for keys actually sent.
    $cf = $dir . '/autokeys.json';
    $h = @fopen($cf, 'c+');
    if (!$h || !flock($h, LOCK_EX)) { tester_note('Tester key needs you', "A new tester signed up; the daily count could not be read.\n" . $hand); return; }
    $c = json_decode(stream_get_contents($h) ?: '{}', true);
    $today = gmdate('Y-m-d');
    if (!is_array($c) || ($c['day'] ?? '') !== $today) { $c = array('day' => $today, 'sent' => 0); }
    if ((int)$c['sent'] >= $max_per_day) {
        flock($h, LOCK_UN); fclose($h);
        tester_note('Tester key needs you', "A new tester signed up after today's $max_per_day automatic keys.\n" . $hand); return;
    }
    $ask = array('email' => $email, 'plan' => 'tester', 'product' => 'padspan', 'email_it' => 1);
    if ($ref !== '') { $ask['leave_terms'] = 1; $ask['signup'] = $ref; }
    $r = licence_call('issue', $ask, $secret);
    if ($r && !empty($r['ok'])) {
        $c['sent'] = (int)$c['sent'] + 1;
        ftruncate($h, 0); rewind($h); fwrite($h, json_encode($c)); fflush($h);
    }
    flock($h, LOCK_UN); fclose($h);
    if ($r && !empty($r['ok'])) {
        // The grant this sign-up got, on its record. Not kept (no number in the
        // answer): leaving still finds it by signup_ref. The record gone, or
        // another sign-up's now (withdrawn, then signed up again): they left
        // while it was going out, so it is shortened now, from when they left.
        $grant = isset($r['grant']) && is_int($r['grant']) ? $r['grant'] : null;
        $left = '';
        if ($ref !== '') {
            $left = with_store($dir, function (&$db) use ($id, $ref, $grant, $dir, $created) {
                if (isset($db['testers'][$id]['signup_ref']) && $db['testers'][$id]['signup_ref'] === $ref) {
                    if ($grant === null) { return array('', false); }
                    $db['testers'][$id]['grant'] = $grant;
                    return array('', true);
                }
                return array(tester_left_at($dir, $id, $created), false);
            });
        }
        $after = '';
        if (is_string($left) && $left !== '') {
            $gone = array('created' => $created, 'signup_ref' => $ref) + ($grant !== null ? array('grant' => $grant) : array());
            $k = tester_leave($gone, false, $left);
            $after = $k === null
                ? "\nThey stopped being a tester at $left UTC, before it went out, and the licence server could not shorten it.\n" .
                  "Shorten it by hand: licence API, action tester_leave, with signup, grant (when known), signed_up and left_at as below.\n\n" .
                  "  signup   : $ref\n  grant    : " . ($grant !== null ? $grant : '(not known: leave it out)') .
                  "\n  signed_up: " . tester_utc($created) . "\n  left_at  : $left\n"
                : "\nThey stopped being a tester at $left UTC, before it went out, so it was shortened at once: " .
                  ($k['change'] ? 'it now ends ' . $k['expires_at'] : 'it stays as it is (' . $k['why'] . ')') . ".\n";
        }
        tester_note('Tester key sent', "A new tester signed up and their tester key went out automatically.\n\n  email   : $email\n  expires : " . ($r['expires_at'] ?? '?') . "\n" . $after);
    } elseif ($r && ($r['status'] ?? '') === 'free_offers_used') {
        tester_note('Tester key needs you', "A new tester signed up whose email has had 2 free offers in a row, so the licence server gave no tester key.\n" .
            "Their sign-up was kept and answered as any other: nothing told them. Email them, or issue it by hand with\n" .
            "override=1 if it should go anyway (licence API, plan tester$terms).\n\n  email: $email\n");
    } else {
        tester_note('Tester key needs you', "A new tester signed up; the licence server refused or failed the key.\n" . $hand);
    }
}
// `php tester.php selfcheck`: the nightly pull (server/pull_padspan_telemetry.sh)
// runs it on this server as www-data; the web never reaches it (PHP_SAPI is
// 'cli' only on the command line). Can a key go out right now, and what does
// each tester hold? One JSON line of yes/no, a count and each tester_id's key
// status (keyed, pro, none, noemail, error), never an address, a key or the secret.
// Exit 0 when the key path works, 1 when it does not, 2 on a wrong argument.
// It also deletes a previews.json from an earlier UTC day (its key and counts),
// so they are not kept until a later day's first preview; one a preview holds
// right now is today's, and is left.
function tester_selfcheck($dir, $args) {
    if (!isset($args[1]) || $args[1] !== 'selfcheck') { fwrite(STDERR, "usage: php tester.php selfcheck\n"); return 2; }
    $pf = $dir . '/previews.json';
    $ph = @fopen($pf, 'r');
    if ($ph && flock($ph, LOCK_EX | LOCK_NB)) {
        $p = json_decode((string)stream_get_contents($ph, 65536), true);
        if (!is_array($p) || ($p['day'] ?? '') !== gmdate('Y-m-d')) { @unlink($pf); }
        flock($ph, LOCK_UN);
    }
    if ($ph) { fclose($ph); }
    $secret = licence_secret();
    $lookup = false;
    if ($secret !== '') {
        // An address that can hold nothing: an answer proves the lookup works.
        $probe = licence_call('staff_lookup', array('email' => 'selfcheck@padspan.invalid', 'secret' => $secret), $secret);
        $lookup = $probe && !empty($probe['ok']) && isset($probe['licenses']) && is_array($probe['licenses']);
    }
    $db = json_decode((string)@file_get_contents($dir . '/testers.json'), true);
    $testers = (is_array($db) && isset($db['testers']) && is_array($db['testers'])) ? $db['testers'] : array();
    $status = array();
    foreach ($testers as $id => $rec) {
        $email = (is_array($rec) && isset($rec['contact']['email']) && is_string($rec['contact']['email'])) ? $rec['contact']['email'] : '';
        if ($email === '') { $status[$id] = 'noemail'; continue; }
        $look = $lookup ? licence_call('staff_lookup', array('email' => $email, 'secret' => $secret), $secret) : null;
        if (!$look || empty($look['ok']) || !isset($look['licenses']) || !is_array($look['licenses'])) { $status[$id] = 'error'; continue; }
        $s = 'none';
        foreach ($look['licenses'] as $l) {
            $plan = isset($l['plan']) ? (string)$l['plan'] : '';
            if ($plan === 'tester' || $plan === 'lifetime') { $s = 'keyed'; break; }
            if ($plan === 'pro' && empty($l['expired'])) { $s = 'pro'; }
        }
        $status[$id] = $s;
    }
    $ok = $secret !== '' && $lookup && !in_array('error', $status, true);
    echo json_encode(array('ok' => $ok, 'secret' => $secret !== '', 'lookup' => $lookup, 'testers' => count($testers),
        'status' => $status ? $status : new stdClass())) . "\n";
    return $ok ? 0 : 1;
}

// The nightly self-check (tester_selfcheck above); a web request never takes this branch.
if (PHP_SAPI === 'cli' && !isset($_SERVER['REQUEST_METHOD'])) { exit(tester_selfcheck($DIR, isset($argv) ? $argv : array())); }
header('Content-Type: application/json');
header('Cache-Control: no-store');
if ($_SERVER['REQUEST_METHOD'] !== 'POST') { reply(405, 'method', 'POST only.'); }
$raw = file_get_contents('php://input', false, null, 0, $MAX + 1);
if ($raw === false || strlen($raw) > $MAX) { reply(413, 'size', 'That is too long (over 4 KB).'); }
if (!(json_decode($raw) instanceof stdClass)) { reply(400, 'json', 'That is not a JSON object.'); }
$r = json_decode($raw, true);
if (!isset($r['schema']) || $r['schema'] !== 1) { reply(400, 'schema', 'Unknown schema.'); }
$action = (isset($r['action']) && is_string($r['action'])) ? $r['action'] : '';
if (!in_array($action, array('signup', 'update', 'withdraw', 'leave_preview'), true)) { reply(400, 'action', 'Unknown action.'); }
$id = (isset($r['tester_id']) && is_string($r['tester_id'])) ? strtolower($r['tester_id']) : '';
if (!preg_match($UUID_RX, $id)) { reply(400, 'id', 'The tester ID is not a UUID.'); }

// What leaving does to the tester key of a record on the early-leave terms:
// the licence server's tester_leave for the key this sign-up got (its
// signup_ref, and its grant when known), from the record's `created`, and
// from $left (UTC "Y-m-d H:i:s": when they left) when given. $dry: only say
// it. array(change, expires_at, why), or null when it could not be asked; the
// date only when the key changes. A sign-up that got no key of its own: why
// not_this_signup, no date. `why` is for this file's notes: the panel is told
// only what tester_said() keeps.
function tester_leave($rec, $dry, $left = '') {
    $secret = licence_secret();
    $since = strtotime((string)($rec['created'] ?? ''));
    $ref = isset($rec['signup_ref']) && is_string($rec['signup_ref']) ? $rec['signup_ref'] : '';
    if ($secret === '' || $since === false || $ref === '') { return null; }
    $ask = array('signup' => $ref, 'signed_up' => gmdate('Y-m-d H:i:s', $since));
    if (isset($rec['grant']) && is_int($rec['grant'])) { $ask['grant'] = $rec['grant']; }
    if ($left !== '') { $ask['left_at'] = $left; }
    if ($dry) { $ask['dry'] = 1; }
    $a = licence_call('tester_leave', $ask, $secret);
    if (!$a || empty($a['ok'])) { return null; }
    $change = !empty($a['change']);
    return array('change' => $change, 'expires_at' => ($change && isset($a['expires_at'])) ? (string)$a['expires_at'] : '',
                 'why' => isset($a['why']) ? (string)$a['why'] : '');
}
// What the panel is told of the key: only whether it changes and, when it
// does, its new end ("your key would end on X"), never why it would not.
function tester_said($k) {
    if ($k === null) { return null; }
    return array('change' => $k['change']) + ($k['change'] && $k['expires_at'] !== '' ? array('expires_at' => $k['expires_at']) : array());
}
// A record's `created` as the licence server takes it (UTC "Y-m-d H:i:s"), or '?'.
function tester_utc($created) {
    $t = strtotime((string)$created);
    return $t === false ? '?' : gmdate('Y-m-d H:i:s', $t);
}
// When sign-up $id, made at $created, left: its first line in withdrawals.log
// from then on (withdraw writes it while the list is locked, so a record found
// gone has its line). UTC "Y-m-d H:i:s"; now when no line can be read (they
// had left by now).
function tester_left_at($dir, $id, $created) {
    $from = strtotime((string)$created);
    $lines = @file($dir . '/withdrawals.log', FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES);
    foreach (is_array($lines) ? $lines : array() as $ln) {
        $w = json_decode($ln, true);
        if (!is_array($w) || ($w['tester_id'] ?? '') !== $id) { continue; }
        $t = strtotime((string)($w['withdrawn_at'] ?? ''));
        if ($t !== false && $from !== false && $t >= $from) { return gmdate('Y-m-d H:i:s', $t); }
    }
    return gmdate('Y-m-d H:i:s');
}
function tester_record($dir, $id) {
    $db = json_decode((string)@file_get_contents($dir . '/testers.json'), true);
    $rec = (is_array($db) && isset($db['testers'][$id]) && is_array($db['testers'][$id])) ? $db['testers'][$id] : null;
    return $rec;
}

// leave_preview asks the licence server each time, so a sign-up on the
// early-leave terms is counted (only such a sign-up: its record is read first,
// and an id with none asks nothing and is never counted): at most $per_id a
// UTC day each, in previews.json, which holds that day's counts only, each
// under hash_hmac with a key made at random for the day. A day's first count
// starts it afresh, and the nightly self-check deletes one from an earlier day
// (tester_selfcheck). Bounded: at most $cap sign-ups a day (every sign-up there
// can be in a day), and only its first 64 KB are ever read. Its lock is never
// waited on for long: held by another preview, this one is refused (null); no
// other action touches the file. False: past a limit; null: the counts could
// not be read, or were busy.
function preview_allowed($dir, $id, $per_id, $cap) {
    $h = @fopen($dir . '/previews.json', 'c+');
    if (!$h) { return null; }
    for ($i = 0; !($got = flock($h, LOCK_EX | LOCK_NB)) && $i < 5; $i++) { usleep(20000); }
    if (!$got) { fclose($h); return null; }
    $c = json_decode((string)stream_get_contents($h, 65536) ?: '{}', true);
    $today = gmdate('Y-m-d');
    if (!is_array($c) || ($c['day'] ?? '') !== $today || !is_string($c['key'] ?? null) || !is_array($c['id'] ?? null)) {
        $c = array('day' => $today, 'key' => bin2hex(random_bytes(16)), 'id' => array());
    }
    $hid = hash_hmac('sha256', $id, $c['key']);
    $n = (int)($c['id'][$hid] ?? 0);
    $ok = $n < $per_id && ($n > 0 || count($c['id']) < $cap);
    if ($ok) {
        $c['id'][$hid] = $n + 1;
        ftruncate($h, 0); rewind($h); fwrite($h, json_encode($c)); fflush($h);
    }
    flock($h, LOCK_UN); fclose($h);
    @chmod($dir . '/previews.json', 0640);
    return $ok;
}

// ── What "Stop being a tester" would do to the key (the panel's confirm) ─────
// Changes nothing. leave_terms false: the record is on the earlier terms (or
// gone), so leaving changes nothing about the key, and nothing is counted.
// Past the day's checks, a 429: the panel's confirm then says the rule
// without a date.
if ($action === 'leave_preview') {
    $rec = tester_record($DIR, $id);
    if (!$rec || empty($rec['leave_terms'])) { reply(200, '', '', array('leave_terms' => false)); }
    $allowed = preview_allowed($DIR, $id, $MAX_PREVIEWS_PER_DAY, $MAX_RECORDS + $MAX_NEW_PER_DAY);
    if ($allowed === null) { reply(500, 'store', 'The server could not check that right now - please try again later.'); }
    if (!$allowed) { reply(429, 'busy', 'Too many checks today. Please try again tomorrow.'); }
    reply(200, '', '', array('leave_terms' => true, 'key' => tester_said(tester_leave($rec, true))));
}

// ── Stop being a tester ──────────────────────────────────────────────────────
// Deleted whole. ok also when there was nothing to delete: the person's goal
// — no record here — holds either way. On the early-leave terms, the key is
// shortened after the delete; a failure there never undoes the delete.
if ($action === 'withdraw') {
    $gone = null;
    $at = time();   // when they left: the log's withdrawn_at and the key's left_at, one moment kept for both
    $deleted = with_store($DIR, function (&$db) use ($id, &$gone) {
        if (!isset($db['testers'][$id])) { return array(false, false); }
        $gone = $db['testers'][$id];
        unset($db['testers'][$id]);
        return array(true, true);
    }, function ($done) use ($DIR, $id, $at) {
        @file_put_contents($DIR . '/withdrawals.log',
            json_encode(array('tester_id' => $id, 'withdrawn_at' => gmdate('c', $at))) . "\n", FILE_APPEND | LOCK_EX);
    });
    if ($deleted === null) { reply(500, 'store', 'The server could not open its list. Nothing was changed - please try again later.'); }
    if ($deleted === true && is_array($gone) && !empty($gone['leave_terms'])) {
        $left = gmdate('Y-m-d H:i:s', $at);
        $key = tester_leave($gone, false, $left);
        $values = "\n\n  email    : " . ($gone['contact']['email'] ?? '?') . "\n  signup   : " . ($gone['signup_ref'] ?? '?') .
            "\n  grant    : " . (isset($gone['grant']) ? $gone['grant'] : '(not known: leave it out)') .
            "\n  signed_up: " . tester_utc($gone['created'] ?? '') . "\n  left_at  : $left\n";
        if ($key === null) {
            tester_note('Tester left: key needs you', "A tester on the early-leave terms stopped being a tester, and the licence server could not shorten their key.\n" .
                "Shorten it by hand: licence API, action tester_leave, with signup, grant (when known), signed_up and left_at as below\n" .
                "(left_at is when they left: the key ends counted from then)." . $values);
        } elseif ($key['why'] === 'not_this_signup' && !isset($gone['grant'])) {
            // No key of their own yet: one still going out is shortened as it goes (tester_key); one held back (the day's
            // automatic keys used, a key to decide by hand) is the owner's, so he is told how to shorten it if he issues it.
            tester_note('Tester left before their key', "A tester on the early-leave terms stopped being a tester before a tester key of their own went out\n" .
                "(held back for you, still going out, or none was due: their email already had one). A key still going out is\n" .
                "shortened as it goes (its \"Tester key sent\" mail says so). If you issue one by hand\n" .
                "(licence API, plan tester, leave_terms=1, signup as below), shorten it at once: action tester_leave, with signup,\n" .
                "grant (the issue's answer), signed_up and left_at as below (left_at is when they left: the key ends counted from then)." . $values);
        }
        reply(200, '', '', array('leave_terms' => true, 'key' => tester_said($key)));
    }
    reply(200);
}

// ── Sign up, or update ───────────────────────────────────────────────────────
if (!isset($r['consent']) || $r['consent'] !== true) { reply(400, 'consent', 'Consent is required to sign up.'); }
$c = (isset($r['contact']) && is_array($r['contact'])) ? $r['contact'] : array();
$email = (isset($c['email']) && is_string($c['email'])) ? $c['email'] : '';
if ($email === '' || strlen($email) > $LIMITS['email'] || !preg_match($EMAIL_RX, $email)) {
    reply(400, 'email', "That email address doesn't look right.");
}
$contact = array('email' => $email);
if (isset($c['github']) && $c['github'] !== '') {
    if (!is_string($c['github']) || !preg_match($GITHUB_RX, $c['github'])) {
        reply(400, 'github', "That GitHub username doesn't look right.");
    }
    $contact['github'] = $c['github'];
}
if (isset($c['name']) && $c['name'] !== '') {
    if (!is_string($c['name']) || chars($c['name']) > $LIMITS['name'] || preg_match('/[\x00-\x1f\x7f]/', $c['name'])) {
        reply(400, 'name', 'The name is too long, or not plain text.');
    }
    $contact['name'] = $c['name'];
}
$given = (isset($r['interests']) && is_array($r['interests'])) ? $r['interests'] : array();
$interests = array();
foreach ($INTERESTS as $k) {
    if (in_array($k, $given, true)) { $interests[] = $k; }
}
$rec = array('tester_id' => $id, 'contact' => $contact, 'interests' => $interests);
if (in_array('other', $interests, true) && isset($r['interests_other']) && $r['interests_other'] !== '') {
    $o = $r['interests_other'];
    if (!is_string($o) || chars($o) > $LIMITS['interests_other'] || preg_match('/[\x00-\x1f\x7f]/', $o)) {
        reply(400, 'interests_other', "'Other' is too long, or not plain text.");
    }
    $rec['interests_other'] = $o;
}
if (isset($r['notes']) && $r['notes'] !== '') {
    $n = $r['notes'];
    if (!is_string($n) || chars($n) > $LIMITS['notes'] || preg_match('/[\x00-\x08\x0b-\x1f\x7f]/', $n)) {
        reply(400, 'notes', 'The notes are too long (500 characters at most), or not plain text.');
    }
    $rec['notes'] = $n;
}
if (isset($r['timezone']) && $r['timezone'] !== '') {
    $tz = $r['timezone'];
    if (!is_string($tz) || strlen($tz) > $LIMITS['timezone'] || !preg_match($TIMEZONE_RX, $tz)) {
        reply(400, 'timezone', "That time zone doesn't look right.");
    }
    $rec['timezone'] = $tz;
}
$checked = array(
    'your name' => isset($contact['name']) ? $contact['name'] : '',
    'the GitHub username' => isset($contact['github']) ? $contact['github'] : '',
    "'Other'" => isset($rec['interests_other']) ? $rec['interests_other'] : '',
    'your notes' => isset($rec['notes']) ? $rec['notes'] : '',
);
foreach ($checked as $where => $text) {
    $what = secret_in($text, $SECRETS);
    if ($what !== '') {
        reply(400, 'secret', "That looks like $what in $where - please take it out. A sign-up never needs one.");
    }
}
$setup = array();
if (isset($r['setup']) && is_array($r['setup'])) {
    foreach ($SETUP_KEYS as $k) {
        if (!array_key_exists($k, $r['setup'])) { continue; }
        $v = setup_value($r['setup'][$k]);
        if ($v !== null) { $setup[$k] = $v; }
    }
}
$rec['setup'] = $setup ? $setup : new stdClass();
if (isset($r['version']) && is_string($r['version']) && preg_match('/^[A-Za-z0-9._+-]{1,32}$/D', $r['version'])) {
    $rec['version'] = $r['version'];
}
if (isset($r['link_install_id']) && is_string($r['link_install_id'])
        && preg_match($UUID_RX, strtolower($r['link_install_id']))) {
    $rec['link_install_id'] = strtolower($r['link_install_id']);
}

// The early-leave terms: only a first sign-up from a PadSpan that showed them.
$terms_asked = isset($r['leave_terms']) && $r['leave_terms'] === 1;
$terms = false;
$ref = '';

$today = gmdate('Y-m-d');
$now = gmdate('c');
$count = 0;
$result = with_store($DIR, function (&$db) use ($id, $rec, $today, $now, $MAX_RECORDS, $MAX_NEW_PER_DAY, $terms_asked, &$count, &$terms, &$ref) {
    $old = (isset($db['testers'][$id]) && is_array($db['testers'][$id])) ? $db['testers'][$id] : null;
    if ($old === null) {
        if (count($db['testers']) >= $MAX_RECORDS) { return array('full', false); }
        $g = $db['guard'];
        if (!isset($g['day']) || $g['day'] !== $today || !isset($g['new'])) { $g = array('day' => $today, 'new' => 0); }
        if ((int)$g['new'] >= $MAX_NEW_PER_DAY) { return array('busy', false); }
        $g['new'] = (int)$g['new'] + 1;
        $db['guard'] = $g;
    }
    $rec['created'] = ($old !== null && isset($old['created'])) ? $old['created'] : $now;
    $rec['updated'] = $now;
    // Kept as the first sign-up set it: an update never moves a tester between
    // terms, nor to another key (its reference and grant stay as they were).
    $terms = $old !== null ? !empty($old['leave_terms']) : $terms_asked;
    if ($terms) {
        $rec['leave_terms'] = 1;
        $rec['signup_ref'] = ($old !== null && isset($old['signup_ref']) && is_string($old['signup_ref'])) ? $old['signup_ref'] : bin2hex(random_bytes(16));
        if ($old !== null && isset($old['grant'])) { $rec['grant'] = $old['grant']; }
        $ref = $rec['signup_ref'];
    }
    $db['testers'][$id] = $rec;   // replaced whole: whatever was left out is gone
    $count = count($db['testers']);
    return array($old === null ? 'new' : 'ok', true);
});
if ($result === null) { reply(500, 'store', 'The server could not save it right now. Nothing was kept - please try again later.'); }
if ($result === 'full') { reply(503, 'full', 'The tester list is full at the moment. Thank you - please try again later.'); }
if ($result === 'busy') { reply(429, 'busy', 'Too many sign-ups today. Please try again tomorrow.'); }
if ($result === 'new') {
    // Answer first. The key takes two licence-server calls (8 s each) and a
    // mail; done before the reply they could outlast HA's 15 s wait, and HA
    // then said "could not reach" for a sign-up that was kept and keyed.
    ignore_user_abort(true);
    http_response_code(200);
    echo json_encode(array('ok' => true) + ($terms ? array('leave_terms' => true) : array()));
    if (function_exists('fastcgi_finish_request')) { fastcgi_finish_request(); }
    tester_key($rec['contact']['email'], $DIR, $MAX_KEYS_PER_DAY, $id, $terms ? $ref : '', $now);
    if ($count >= $MAX_RECORDS) { tester_offer_full($count); }
    exit;
}
reply(200, '', '', $terms ? array('leave_terms' => true) : array());
