<?php
// PadSpan HA — install-base dashboard feed (developer only).
// Deploy at https://padspan.traks.ca/api/stats.php beside telemetry.php.
//
// Aggregates two things nothing else reads together:
//   1. the opt-in usage reports in private/padspan-telemetry/*.jsonl
//      (counts, versions, flags — see telemetry.php), and
//   2. the update-check ping log private/padspan-pings.log, which is the only
//      signal from the installs that did NOT opt in. Its IP column is used
//      here solely to count distinct callers per day, and is never emitted:
//      what leaves this file is "N distinct installs pinged on this day on
//      this version", nothing that could name one.
//
// Access: the caller presents a PadSpan Pro key in the X-PadSpan-Key header.
// Its SHA-256 must appear in private/padspan-dev-keys (one hex hash per
// line). There is no "valid Pro key" path — a Pro customer is not the
// developer, and this is other people's installs. A missing or unknown key
// is a 403 with no detail. The integration shows the view only in Dev mode
// at Pro tier, but that is a courtesy; this check is the gate. The one other
// way in is server/pad_report/data.php (pad.traks.ca), which includes this
// file after its own password check and defines PADSPAN_STATS_TRUSTED.
//
// The answer is cached for CACHE_S seconds in private/ so a panel polling
// every minute re-reads the spool once.

$PRIV  = __DIR__ . '/../../../private';
$DIR   = $PRIV . '/padspan-telemetry';
$PINGS = $PRIV . '/padspan-pings.log';
$KEYS  = $PRIV . '/padspan-dev-keys';
$CACHE = $PRIV . '/padspan-stats-cache.json';
// Optional: install ids (one per line) left out of the one-screen count
// below, such as the owner's own house. No file: nothing left out.
$OWN   = $PRIV . '/padspan-own-installs';
$CACHE_S = 600;
$WINDOW_DAYS = 30;      // distributions and per-day series
$ACTIVE_DAYS = 7;       // "active" = reported within this many days
$LAPSED_DAYS = 14;      // "lapsed" = seen before, silent this long

header('Content-Type: application/json');
header('Cache-Control: no-store');

// ── gate ─────────────────────────────────────────────────────────────────────
$presented = isset($_SERVER['HTTP_X_PADSPAN_KEY']) ? trim((string)$_SERVER['HTTP_X_PADSPAN_KEY']) : '';
$ok = defined('PADSPAN_STATS_TRUSTED');
if (!$ok && $presented !== '' && is_readable($KEYS)) {
    $want = hash('sha256', $presented);
    foreach (file($KEYS, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
        $line = trim($line);
        if ($line === '' || $line[0] === '#') { continue; }
        if (hash_equals(strtolower($line), $want)) { $ok = true; break; }
    }
}
if (!$ok) { http_response_code(403); echo '{"ok":false}'; exit; }

// ── cache ────────────────────────────────────────────────────────────────────
if (is_readable($CACHE) && (time() - filemtime($CACHE)) < $CACHE_S && empty($_GET['fresh'])) {
    readfile($CACHE); exit;
}

// ── helpers ──────────────────────────────────────────────────────────────────
// The per-day chart and "today" read in the developer's own timezone, not
// the server's UTC clock — a day genuinely starts and ends when it does for
// the one person reading this dashboard. Only these two (the chart's own
// buckets, and "today" which is the chart's last bucket restated as a
// headline number) — the window cutoffs below stay UTC, since those are
// N-days-back arithmetic, not a calendar boundary anyone is looking at.
$PACIFIC_TZ = new DateTimeZone('America/Vancouver');
function pacific_day($ts) {
    global $PACIFIC_TZ;
    // Accepts a Unix timestamp (int, from time()) or anything DateTime parses
    // natively — gmdate('c') (ISO-8601 with offset) is what both the report
    // spool's recv_ts and the ping log's own timestamp are stored as.
    $dt = is_int($ts) ? new DateTime('@' . $ts) : new DateTime($ts);
    $dt->setTimezone($PACIFIC_TZ);
    return $dt->format('Y-m-d');
}
function bucket($v, $edges) {
    foreach ($edges as $e) { if ($v <= $e) { return '<= ' . $e; } }
    return '> ' . $edges[count($edges) - 1];
}
function incr(&$arr, $k, $n = 1) { $arr[$k] = (isset($arr[$k]) ? $arr[$k] : 0) + $n; }
function as_map($v) { return is_array($v) ? $v : array(); }   // PHP re-encodes {} as []

$today = pacific_day(time());
$cutoff = gmdate('Y-m-d', time() - $WINDOW_DAYS * 86400);
$active_cut = gmdate('Y-m-d', time() - $ACTIVE_DAYS * 86400);
$lapsed_cut = gmdate('Y-m-d', time() - $LAPSED_DAYS * 86400);

// ── load the reports: one row per install per day, last report of the day wins
$rows = array();            // "$id|$day" => report
$first_seen = array();      // id => earliest day in the spool
$last_seen = array();       // id => latest day
$days_reported = array();   // id => count of distinct days
$first_age = array();       // id => env.install_age in its earliest report (0.38.173+), or null
$first_age_day = array();
$spool_first_day = null;
foreach (glob($DIR . '/*.jsonl') as $f) {
    $day = basename($f, '.jsonl');
    if ($spool_first_day === null || $day < $spool_first_day) { $spool_first_day = $day; }
    $fh = fopen($f, 'r');
    if (!$fh) { continue; }
    while (($line = fgets($fh)) !== false) {
        $rec = json_decode($line, true);
        if (!is_array($rec) || !isset($rec['report']['install_id'])) { continue; }
        $r = $rec['report'];
        $id = (string)$r['install_id'];
        // recv_ts (added alongside recv_day) carries real time-of-day, so a
        // report can be bucketed into the day it actually landed in Pacific
        // time. Older records (before recv_ts existed) have no time-of-day
        // to convert — recv_day is already a bare UTC calendar day, and
        // there's no way to recover which Pacific day that really was, so
        // it's used as-is rather than guessed at.
        $d = isset($rec['recv_ts']) ? pacific_day($rec['recv_ts'])
           : (isset($rec['recv_day']) ? (string)$rec['recv_day'] : $day);
        $rows[$id . '|' . $d] = $r;
        if (!isset($first_age_day[$id]) || $d < $first_age_day[$id]) {
            $first_age_day[$id] = $d;
            $e0 = isset($r['env']) && is_array($r['env']) ? $r['env'] : array();
            $first_age[$id] = isset($e0['install_age']) && is_string($e0['install_age']) ? $e0['install_age'] : null;
        }
        if (!isset($first_seen[$id]) || $d < $first_seen[$id]) { $first_seen[$id] = $d; }
        if (!isset($last_seen[$id]) || $d > $last_seen[$id]) { $last_seen[$id] = $d; }
    }
    fclose($fh);
}
foreach (array_keys($rows) as $k) { incr($days_reported, substr($k, 0, strpos($k, '|'))); }

// The ledger outlives the spool (telemetry.php keeps it): lifetime counts come
// from there, so trimming the spool at 90 days does not make installs vanish.
$ledger = array();
if (is_readable($DIR . '/installs.json')) {
    $ledger = as_map(json_decode((string)file_get_contents($DIR . '/installs.json'), true));
}
foreach ($ledger as $id => $e) {
    if (!isset($first_seen[$id]) || (isset($e['first']) && $e['first'] < $first_seen[$id])) { $first_seen[$id] = isset($e['first']) ? $e['first'] : (isset($first_seen[$id]) ? $first_seen[$id] : null); }
    if (!isset($last_seen[$id]) || (isset($e['last']) && $e['last'] > $last_seen[$id])) { $last_seen[$id] = isset($e['last']) ? $e['last'] : (isset($last_seen[$id]) ? $last_seen[$id] : null); }
    if (isset($e['days']) && (!isset($days_reported[$id]) || $e['days'] > $days_reported[$id])) { $days_reported[$id] = (int)$e['days']; }
}

// ── latest report per install ────────────────────────────────────────────────
$latest = array();          // id => report (most recent day)
$latest_day = array();
foreach ($rows as $k => $r) {
    list($id, $d) = explode('|', $k, 2);
    if (!isset($latest_day[$id]) || $d > $latest_day[$id]) { $latest_day[$id] = $d; $latest[$id] = $r; }
}

// ── installs ─────────────────────────────────────────────────────────────────
$installs = array('lifetime' => count($first_seen), 'active' => 0, 'reporting_window' => 0,
                  'new_window' => 0, 'lapsed' => 0, 'pro' => 0, 'bright' => 0);
foreach ($first_seen as $id => $fd) {
    $ld = isset($last_seen[$id]) ? $last_seen[$id] : $fd;
    if ($ld >= $active_cut) { $installs['active']++; }
    if ($ld >= $cutoff) { $installs['reporting_window']++; }
    if ($fd >= $cutoff) { $installs['new_window']++; }
    if ($ld < $lapsed_cut) { $installs['lapsed']++; }
}
foreach ($latest as $r) {
    if (isset($r['tier']) && $r['tier'] === 'pro') { $installs['pro']++; }
    if (isset($r['edition']) && $r['edition'] === 'bright') { $installs['bright']++; }
}

// ── per-day series (reports, distinct installs) over the window ──────────────
$per_day = array();
for ($i = $WINDOW_DAYS - 1; $i >= 0; $i--) {
    $d = pacific_day(time() - $i * 86400);
    $per_day[$d] = array('day' => $d, 'reports' => 0, 'installs' => 0, 'pings' => 0);
}
foreach ($rows as $k => $r) {
    list($id, $d) = explode('|', $k, 2);
    if (isset($per_day[$d])) { $per_day[$d]['reports']++; $per_day[$d]['installs']++; }
}

// ── update-check pings: distinct callers per day and per version, IPs hashed
//    on the way through and discarded. This is the whole install base, not
//    the opted-in slice. ────────────────────────────────────────────────────
$ping = array('distinct_window' => 0, 'distinct_today' => 0, 'by_version' => array(),
              'first_day' => null, 'lines_window' => 0);
if (is_readable($PINGS)) {
    $seen_window = array(); $seen_today = array(); $seen_day = array(); $ver_seen = array();
    $fh = fopen($PINGS, 'r');
    while (($line = fgets($fh)) !== false) {
        $p = explode("\t", rtrim($line, "\n"));
        if (count($p) < 3) { continue; }
        // $p[0] is gmdate('c') (version.php) — full ISO-8601 with offset, so
        // every ping ever logged can be re-bucketed into its real Pacific
        // day, not just ones logged going forward.
        $d = pacific_day($p[0]);
        if ($ping['first_day'] === null || $d < $ping['first_day']) { $ping['first_day'] = $d; }
        if ($d < $cutoff) { continue; }
        $h = hash('sha256', $p[1]);          // never stored, never emitted
        $v = $p[2] !== '' ? $p[2] : '-';
        $ping['lines_window']++;
        $seen_window[$h] = 1;
        if ($d === $today) { $seen_today[$h] = 1; }
        $seen_day[$d][$h] = 1;
        // last version seen per caller wins, so an upgrade moves the caller
        $ver_seen[$h] = $v;
    }
    fclose($fh);
    $ping['distinct_window'] = count($seen_window);
    $ping['distinct_today'] = count($seen_today);
    foreach ($ver_seen as $h => $v) { incr($ping['by_version'], $v); }
    arsort($ping['by_version']);
    foreach ($seen_day as $d => $hs) { if (isset($per_day[$d])) { $per_day[$d]['pings'] = count($hs); } }
}

// ── distributions from the latest report of each install ─────────────────────
$dist = array('version' => array(), 'ha_version' => array(), 'python' => array(), 'tier' => array(),
              'country' => array(), 'language' => array(),
              'scanners' => array(), 'floors' => array(), 'rooms' => array(), 'maps' => array(),
              'calibration_points' => array(), 'irks' => array(), 'walls' => array(),
              'placed_lights' => array(), 'objects_total' => array());
$edges = array(
    'scanners' => array(2, 4, 8, 16, 32), 'floors' => array(1, 2, 3, 5), 'rooms' => array(4, 8, 12, 24, 48),
    'maps' => array(0, 1, 2, 3, 6), 'calibration_points' => array(0, 10, 50, 200, 1000),
    'irks' => array(0, 1, 2, 4, 8), 'walls' => array(0, 20, 60, 200), 'placed_lights' => array(0, 10, 40, 100),
    'objects_total' => array(200, 1000, 3000, 10000),
);
$integrations = array(); $features = array(); $flags = array(); $scanner_kinds = array();
// How the Overview and the screens are set up (0.38.162): installs with each
// changed setting (features.ov_*: "ov_house:gap_tight"), each listed screen's
// words (env.screens: "screen:atlas_3d", screens counted, not installs), how
// many screens a house lists, and Pro screen switches on below Pro.
$overview = array();
// One screen up all day (env.top_screen, 2026-11-22: "get it so people want
// it up on one screen all the time"): houses whose busiest single screen
// showed PadSpan 90% or more of the report's window, all hours and 07:00-23:00;
// a window under 12 h (8 h of 07-23) is too short to tell. Older builds send
// no env.top_screen: their client_fps minutes, summed over every screen of
// the house, against 24 h (16 h), marked summed. Houses in $OWN left out.
$own = array();
if (is_readable($OWN)) {
    foreach (file($OWN, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) as $line) {
        $line = trim($line);
        if ($line !== '' && $line[0] !== '#') { $own[$line] = true; }
    }
}
$screen_up = array('all' => array('up' => 0, 'of' => 0, 'short' => 0), '7_23' => array('up' => 0, 'of' => 0, 'short' => 0),
                   'summed' => array('all' => array('up' => 0, 'of' => 0), '7_23' => array('up' => 0, 'of' => 0)),
                   'left_out' => 0);
// The AI Task chosen for photos (env.ai.task, 0.38.187): local, cloud,
// unknown or unready, from each install's latest report where it chose one.
$ai = array();
// BLE scan mode. HA 2026.6 flipped the default for every ESPHome proxy from
// active to auto, so most installs are now scanning passively without having
// chosen to. Radio-level counts say how much of the fleet is in each mode;
// the install-level tallies say how many PEOPLE deliberately pinned one, which
// is the question worth answering. `requested` is the choice, `mode` is the
// momentary state - an auto scanner reads passive nearly all the time.
$scan_modes = array(); $scan_modes_requested = array();
$scan_mode_installs = array('any_active' => 0, 'any_passive_pinned' => 0, 'all_auto' => 0, 'no_data' => 0);
$env_sum = array('scanners' => 0, 'floors' => 0, 'rooms' => 0, 'calibration_points' => 0, 'irks' => 0);
$identity = array('with_irks' => 0, 'resolving' => 0, 'silent' => 0, 'private_ble_device' => 0,
                  'capture_installs' => 0, 'capture_keys' => 0, 'capture_keys_resolving' => 0);
// Advanced-feature adoption: installs (not raw item counts — one house with
// 20 motion sensors should not outweigh 20 houses with one each) that have
// placed at least one of the newer classes, or touched the pro-only type
// override. `placed_by_domain`/`light_type_overrides_by_kind` are per-domain
// counts (never entity ids), added the day these features needed a way to
// answer "is anyone actually using this" instead of just "how many lights".
$adoption = array('motion_sensors' => 0, 'temp_sensors' => 0, 'fans' => 0, 'type_overrides' => 0);
$type_override_kinds = array();
// Live Aboard's stairs (env.stairs, 0.38.193): homes with any, and their sums.
$stairs = array('installs' => 0, 'total' => 0, 'ai_kept' => 0, 'within' => 0);
// Recent fixes at work (0.38.175/176/191): installs where each one acted.
$fixes = array('shelly_mac' => 0, 'shelly_area_via' => 0, 'forensics_on' => 0, 'forensics_paused_licence' => 0);
$geometry = array('faulted' => 0, 'anchor_faulted' => 0, 'no_anchor' => 0, 'no_anchor_known' => 0,
                  'floors_default' => 0, 'z_uniform' => 0, 'cal_no_floor' => 0, 'multi_floor' => 0);
// Every env and health field, folded the same way whatever it is (2026-10-29,
// "make sure the opt in is complete"): ~35 fields were sent and never added
// up anywhere. Per field: the homes that sent it, and by type — true/false
// counts, a sum and how many above zero, or each value's count (a word, or a
// "key:value" one level into an object). The page shows the ones it has no
// card for. Capped at 25 values a field.
$fields = array('env' => array(), 'health' => array());
function fold_value(&$slot, $v, $prefix = '') {
    if (is_bool($v)) { incr($slot['values'], $prefix . ($v ? 'yes' : 'no')); return; }
    if (is_int($v) || is_float($v)) {
        if ($prefix === '') { $slot['sum'] += $v; if ($v > 0) { $slot['above_zero']++; } }
        else { incr($slot['sums'], rtrim($prefix, ':'), $v); }
        return;
    }
    if (is_string($v)) { incr($slot['values'], $prefix . substr($v, 0, 40)); return; }
    if (is_array($v)) {
        if ($prefix !== '') { incr($slot['values'], rtrim($prefix, ':')); return; }
        $list = array_keys($v) === range(0, count($v) - 1);
        if ($list) { $slot['sum'] += count($v); if (count($v) > 0) { $slot['above_zero']++; } return; }
        foreach ($v as $k2 => $v2) { fold_value($slot, $v2, substr((string)$k2, 0, 40) . ':'); }
    }
}
function fold_fields(&$into, $section) {
    foreach (as_map($section) as $k => $v) {
        if ($v === null) { continue; }
        if (!isset($into[$k])) { $into[$k] = array('installs' => 0, 'sum' => 0, 'above_zero' => 0, 'values' => array(), 'sums' => array()); }
        $into[$k]['installs']++;
        fold_value($into[$k], $v);
    }
}
// The free basics' first Pacific day (const.FREE_BASICS_FROM_TS, views/editions.js FREE_BASICS_FROM).
$FREE_BASICS_FROM_DAY = '2026-12-01';
foreach ($latest as $id => $r) {
    $e = as_map(isset($r['env']) ? $r['env'] : null);
    $h = as_map(isset($r['health']) ? $r['health'] : null);
    fold_fields($fields['env'], $e);
    fold_fields($fields['health'], $h);
    incr($dist['version'], isset($r['version']) ? (string)$r['version'] : '?');
    incr($dist['ha_version'], isset($r['ha_version']) ? (string)$r['ha_version'] : '?');
    incr($dist['python'], isset($r['python']) ? (string)$r['python'] : '?');
    // The country and language set in HA (0.38.148+); older reports have neither.
    incr($dist['country'], isset($r['country']) && is_string($r['country']) ? $r['country'] : '?');
    incr($dist['language'], isset($r['language']) && is_string($r['language']) ? $r['language'] : '?');
    incr($dist['tier'], (isset($r['edition']) ? $r['edition'] : '?') . '/' . (isset($r['tier']) ? $r['tier'] : '?'));
    foreach ($edges as $k => $ed) { incr($dist[$k], bucket((int)(isset($e[$k]) ? $e[$k] : 0), $ed)); }
    foreach ($env_sum as $k => $_) { $env_sum[$k] += (int)(isset($e[$k]) ? $e[$k] : 0); }
    $pbd = as_map(isset($e['placed_by_domain']) ? $e['placed_by_domain'] : null);
    if ((int)(isset($pbd['motion_sensor']) ? $pbd['motion_sensor'] : 0) > 0) { $adoption['motion_sensors']++; }
    if ((int)(isset($pbd['temp_sensor']) ? $pbd['temp_sensor'] : 0) > 0) { $adoption['temp_sensors']++; }
    if ((int)(isset($pbd['fan']) ? $pbd['fan'] : 0) > 0) { $adoption['fans']++; }
    $tob = as_map(isset($e['light_type_overrides_by_kind']) ? $e['light_type_overrides_by_kind'] : null);
    if (count($tob)) {
        $adoption['type_overrides']++;
        foreach ($tob as $k => $n) { incr($type_override_kinds, $k, (int)$n); }
    }
    foreach (as_map(isset($e['integrations']) ? $e['integrations'] : null) as $k => $n) { if ((int)$n > 0) { incr($integrations, $k); } }
    foreach (as_map(isset($e['scanner_kinds']) ? $e['scanner_kinds'] : null) as $k => $n) { incr($scanner_kinds, $k, (int)$n); }
    foreach (as_map(isset($e['scan_modes']) ? $e['scan_modes'] : null) as $k => $n) { incr($scan_modes, $k, (int)$n); }
    $req = as_map(isset($e['scan_modes_requested']) ? $e['scan_modes_requested'] : null);
    foreach ($req as $k => $n) { incr($scan_modes_requested, $k, (int)$n); }
    // One install counted once, by what it deliberately pinned. An install
    // reporting nothing here is an older PadSpan, not an install with no
    // radios - keep it separate so 'all_auto' is not inflated by silence.
    if (!count($req)) {
        $scan_mode_installs['no_data']++;
    } else {
        $act = (int)(isset($req['active']) ? $req['active'] : 0);
        $pas = (int)(isset($req['passive']) ? $req['passive'] : 0);
        if ($act > 0) { $scan_mode_installs['any_active']++; }
        if ($pas > 0) { $scan_mode_installs['any_passive_pinned']++; }
        if ($act === 0 && $pas === 0) { $scan_mode_installs['all_auto']++; }
    }
    foreach (as_map(isset($r['features']) ? $r['features'] : null) as $k => $v) {
        // Points PadSpan takes by itself from pinned beacons were on for every house until December 2026, so an
        // older version's plain on is nobody's choice; a newer one says whose it is (telemetry.py AUTO_POINTS_WORDS).
        if ($k === 'beacon_auto_calibrate') { incr($features, $v === true ? 'auto_points:was_default' : 'auto_points:off'); }
        elseif ($k === 'auto_points') { if (in_array($v, array('kept', 'on', 'off', 'waiting'), true)) { incr($features, "auto_points:$v"); } }
        elseif ($v === true) { incr($features, $k); }
        elseif (is_array($v) && strpos($k, 'ov_') === 0) { foreach ($v as $w) { if (is_string($w)) { incr($overview, "$k:$w"); } } }
    }
    if (isset($e['stairs']) && is_array($e['stairs'])) {
        $stairs['installs']++;
        foreach (array('total', 'ai_kept', 'within') as $k) { $stairs[$k] += max(0, (int)(isset($e['stairs'][$k]) ? $e['stairs'][$k] : 0)); }
    }
    if (isset($e['ai']) && is_array($e['ai']) && isset($e['ai']['task']) && is_string($e['ai']['task'])
        && in_array($e['ai']['task'], array('local', 'cloud', 'unknown', 'unready'), true)) { incr($ai, $e['ai']['task']); }
    $scr = isset($e['screens']) && is_array($e['screens']) ? $e['screens'] : array();
    if (count($scr)) {
        incr($overview, 'screens_listed:' . count($scr));
        foreach ($scr as $one) { if (is_array($one)) { foreach ($one as $w) { if (is_string($w)) { incr($overview, "screen:$w"); } } } }
    }
    if (isset($own[$id])) { $screen_up['left_out']++; }
    elseif (isset($e['top_screen']) && is_array($e['top_screen'])) {
        $ts = $e['top_screen'];
        foreach (array('all' => array('min', 'window_min', 720), '7_23' => array('min_7_23', 'window_min_7_23', 480)) as $k => $f) {
            if (!isset($ts[$f[0]], $ts[$f[1]]) || !is_numeric($ts[$f[0]]) || !is_numeric($ts[$f[1]])) { continue; }
            if ($ts[$f[1]] < $f[2]) { $screen_up[$k]['short']++; continue; }
            $screen_up[$k]['of']++;
            if ($ts[$f[0]] >= 0.9 * $ts[$f[1]]) { $screen_up[$k]['up']++; }
        }
    } else {
        $fps = 0;
        foreach (as_map(isset($r['usage']) ? $r['usage'] : null) as $ev => $n) {
            if (strpos((string)$ev, 'client_fps:') === 0) { $fps += (int)$n; }
        }
        foreach (array('all' => 1440, '7_23' => 960) as $k => $day) {
            $screen_up['summed'][$k]['of']++;
            if ($fps >= 0.9 * $day) { $screen_up['summed'][$k]['up']++; }
        }
    }
    $ft = as_map(isset($r['features']) ? $r['features'] : null);
    $tier = isset($r['tier']) ? $r['tier'] : '';
    if ($tier !== 'pro') {
        // The 3D house is everyone's from the free basics' Pacific day (const.FREE_BASICS_FROM_TS, 2026-12-01 00:00
        // Pacific): a report from then on is not "switched on without Pro", and every keyless one would count.
        $below = $latest_day[$id] >= $FREE_BASICS_FROM_DAY ? array('overview_atlas') : array('overview_atlas', 'atlas_3d_enabled');
        foreach ($below as $k) { if (isset($ft[$k]) && $ft[$k] === true) { incr($overview, "below_pro:$k"); } }
    }

    // Health flags — installs where the flag is BAD. Each is only counted
    // when the report carries the field (older versions don't), so a zero
    // here means "none bad among those that can say", not "nobody says".
    $bad = array();
    if (isset($h['crypto_ok']) && $h['crypto_ok'] === false) { $bad[] = 'crypto_missing'; }
    if (isset($h['ble_callback_active']) && $h['ble_callback_active'] === false) { $bad[] = 'ble_callback_dead'; }
    if (isset($h['ble_diag_ok']) && $h['ble_diag_ok'] === false) { $bad[] = 'ble_diag_bad'; }
    if (!empty($h['maps_geometry_faulted'])) { $bad[] = 'geometry_faulted'; $geometry['faulted']++; }
    if (!empty($h['geometry_anchor_faulted'])) { $bad[] = 'anchor_faulted'; $geometry['anchor_faulted']++; }
    if (!empty($h['stack_desync'])) { $bad[] = 'stack_desync'; }
    if (!empty($h['irks_silent'])) { $bad[] = 'irks_silent'; }
    if (isset($h['has_metre_anchor'])) { $geometry['no_anchor_known']++; if ($h['has_metre_anchor'] === false) { $bad[] = 'no_metre_anchor'; $geometry['no_anchor']++; } }
    if (!empty($h['floors_all_default'])) { $bad[] = 'floors_all_default'; $geometry['floors_default']++; }
    if (!empty($h['scanner_z_uniform'])) { $bad[] = 'scanner_z_uniform'; $geometry['z_uniform']++; }
    if (!empty($h['radios_ambiguous'])) { $bad[] = 'radios_ambiguous'; }
    if (!empty($h['radios_unresolved'])) { $bad[] = 'radios_unresolved'; }
    if (!empty($h['radios_shelly_mac'])) { $fixes['shelly_mac']++; }
    if (!empty($h['radios_area_via'])) { $fixes['shelly_area_via']++; }
    if (isset($h['forensics_paused_licence'])) { $fixes['forensics_on']++; if ($h['forensics_paused_licence'] === true) { $fixes['forensics_paused_licence']++; } }
    // 0.38.193: rooms on one floor drawn over each other by more than 10 cm.
    if (!empty($h['rooms_overlap'])) { $bad[] = 'rooms_overlap'; }
    // 0.38.177: calibration points or floor plans gone since the last report with no clear/delete recorded.
    if (!empty($h['calibration_points_vanished'])) { $bad[] = 'calibration_points_vanished'; }
    if (!empty($h['maps_vanished'])) { $bad[] = 'maps_vanished'; }
    if (!empty($e['calibration_no_floor'])) { $bad[] = 'calibration_no_floor'; $geometry['cal_no_floor']++; }
    if ((int)(isset($e['floors']) ? $e['floors'] : 0) > 1) { $geometry['multi_floor']++; }
    foreach ($bad as $b) { incr($flags, $b); }

    $nirk = (int)(isset($e['irks']) ? $e['irks'] : 0);
    if ($nirk > 0) {
        $identity['with_irks']++;
        if ((int)(isset($h['irk_devices_resolving']) ? $h['irk_devices_resolving'] : 0) > 0) { $identity['resolving']++; }
        elseif (isset($h['irk_devices_resolving'])) { $identity['silent']++; }
    }
    $ints = as_map(isset($e['integrations']) ? $e['integrations'] : null);
    if ((int)(isset($ints['private_ble_device']) ? $ints['private_ble_device'] : 0) > 0) { $identity['private_ble_device']++; }
    // irk-capture (an ESP32 an iPhone or Apple Watch pairs with, to hand over
    // its key): installs with one in Home Assistant, the keys saved from one,
    // and how many of those keys recognised the phone. Counts only.
    if ((int)(isset($h['irk_capture_boards']) ? $h['irk_capture_boards'] : 0) > 0) { $identity['capture_installs']++; }
    $by_src = as_map(isset($h['irks_by_source']) ? $h['irks_by_source'] : null);
    $by_src_ok = as_map(isset($h['irks_resolving_by_source']) ? $h['irks_resolving_by_source'] : null);
    $identity['capture_keys'] += (int)(isset($by_src['irk_capture']) ? $by_src['irk_capture'] : 0);
    $identity['capture_keys_resolving'] += (int)(isset($by_src_ok['irk_capture']) ? $by_src_ok['irk_capture'] : 0);

    $latest[$id]['_bad'] = $bad;
}
foreach ($dist as $k => $_) { arsort($dist[$k]); }
foreach ($fields as $sec => $_) {
    ksort($fields[$sec]);
    foreach ($fields[$sec] as $k => $_f) {
        arsort($fields[$sec][$k]['values']); arsort($fields[$sec][$k]['sums']);
        $fields[$sec][$k]['values'] = array_slice($fields[$sec][$k]['values'], 0, 25, true);
        $fields[$sec][$k]['sums'] = array_slice($fields[$sec][$k]['sums'], 0, 25, true);
    }
}
arsort($integrations); arsort($features); arsort($flags);

// ── window sums: usage, errors, ui errors ────────────────────────────────────
$usage = array(); $tabs = array(); $ui_errors = array(); $errors = array(); $errors_installs = array();
$usage_installs = array();
foreach ($rows as $k => $r) {
    list($id, $d) = explode('|', $k, 2);
    if ($d < $cutoff) { continue; }
    foreach (as_map(isset($r['usage']) ? $r['usage'] : null) as $ev => $n) {
        $n = (int)$n;
        if (strpos($ev, 'tab:') === 0) { incr($tabs, substr($ev, 4), $n); }
        elseif (strpos($ev, 'ui_error:') === 0) { incr($ui_errors, substr($ev, 9), $n); }
        else { incr($usage, $ev, $n); }
        $usage_installs[$ev][$id] = 1;
    }
    foreach (as_map(isset($r['errors']) ? $r['errors'] : null) as $mod => $n) {
        incr($errors, $mod, (int)$n);
        $errors_installs[$mod][$id] = 1;
    }
}
arsort($usage); arsort($tabs); arsort($ui_errors); arsort($errors);
$errors_out = array();
foreach ($errors as $mod => $n) { $errors_out[$mod] = array('lines' => $n, 'installs' => count($errors_installs[$mod])); }
$usage_out = array();
foreach ($usage as $ev => $n) { $usage_out[$ev] = array('count' => $n, 'installs' => count($usage_installs[$ev])); }
$tabs_out = array();
foreach ($tabs as $t => $n) { $tabs_out[$t] = array('count' => $n, 'installs' => count($usage_installs['tab:' . $t])); }

// ── add-ons (the owner's, 2026-11-25) ────────────────────────────────────────
// The report's top-level `addons` (addon_report.py), from each install's
// latest report: the licence as a word, the add-ons a key carries by time
// left, Pro (a trial or an invite's year) over a kept add-on key, the licence before it changed, the
// features that moved from free into an add-on and how many of those houses
// are on that add-on now, and what each house has that an add-on is for
// (market counts; reach: houses with any of it, and of them already on it).
// Use reads every row's `used` in the window; licence changes read each
// install's rows in day order (and a row's `was`). The funnel (addon_offer:,
// addon_buy:, addon_key:, addon_gained:, addon_gained_in:, addon_sale_card:)
// is in `usage` with every other event; `refused` sets the offers where a
// feature refused an add-on against each install's latest report.
$ADDON_NAMES = array('audio', 'alarm', 'wifi', 'climate', 'timetravel', 'vacation', 'looks', 'forensics', 'insights', 'maps', 'lighting',
                     'vacuum', 'energy', 'c4local');
// Not sold before these moments (licence.ADDON_ON_SALE_FROM): everyone's until then. The moment is read against now
// (PADSPAN_STATS_NOW, a Unix time, when the includer defines one: the tests).
$ADDON_ON_SALE_FROM = array('maps' => '2026-12-01T08:00:00Z', 'vacuum' => '2026-12-01T08:00:00Z');
$ADDON_NOW = defined('PADSPAN_STATS_NOW') ? (int)PADSPAN_STATS_NOW : time();
// Not on sale, no moment yet (licence.NOT_ON_SALE): OS 2 Local for Control4, the specialty. Nothing free moved into
// it, so it is never everyone's: on it is a key carrying it, or Pro.
$ADDON_NOT_ON_SALE = array('c4local', 'forensics', 'energy');   // forensics: part of Presence insights since 2026-11-26; energy: until published
$ADDON_LICENCES = array('free', 'trial', 'pro_year', 'pro_pass', 'pro_life', 'pro_tester', 'bright', 'addon',
                        'lapsed_trial', 'lapsed_pro', 'lapsed_bright', 'lapsed_addon');
$ADDON_REFUSAL = array('busy_times' => array('insights'), 'locate' => array('insights'), 'door_openers' => array('alarm'),
                       'emergency_test' => array('alarm'), 'themes' => array('looks'), 'showcase' => array('looks'),
                       'forensics' => array('insights'), 'power_teams' => array('lighting'), 'team_card' => array('lighting'),
                       'light_design' => array('lighting'), 'vacuum_import' => array('vacuum'), 'features' => array('vacuum'),
                       'c4local_card' => array('c4local'));
$ADDON_MOVED = array('emergency_test' => 'alarm', 'power_teams' => 'lighting', 'circadian' => 'lighting', 'lidar' => 'maps',
                     'robot_vacuum' => 'vacuum');
$ADDON_MARKET = array('alarm' => array('alarm', 'garage', 'gate', 'emergency'), 'climate' => array('temp', 'humidity', 'co2'),
                      'lighting' => array('wled', 'teams', 'colour_bulbs'), 'vacuum' => array('vacuum'));
function addon_part($r) {
    $a = is_array($r) && isset($r['addons']) && is_array($r['addons']) ? $r['addons'] : array();
    return isset($a['licence']) && is_string($a['licence']) ? $a : null;
}
function addon_words($a, $k) {
    $out = array();
    foreach ((isset($a[$k]) && is_array($a[$k]) ? $a[$k] : array()) as $w) { if (is_string($w)) { $out[] = $w; } }
    return $out;
}
// An add-on key carries it and it has not ended: running, in its grace, or kept aside while a trial runs.
function addon_holds($a, $name) {
    $held = as_map(isset($a['held']) ? $a['held'] : null);
    return isset($held[$name]) && $held[$name] !== 'ended' && strpos($a['licence'], 'lapsed_') !== 0;
}
function addon_pro($a) { return strpos($a['licence'], 'pro_') === 0; }
// On sale now: not without a moment yet, and its moment, if it has one, has come.
function addon_sold($name) {
    global $ADDON_ON_SALE_FROM, $ADDON_NOW, $ADDON_NOT_ON_SALE;
    if (in_array($name, $ADDON_NOT_ON_SALE, true)) { return false; }
    return !isset($ADDON_ON_SALE_FROM[$name]) || $ADDON_NOW >= strtotime($ADDON_ON_SALE_FROM[$name]);
}
// Holds it or is on Pro; an add-on not on sale yet before its moment is everyone's (one with no moment yet is not).
function addon_on_it($a, $name) {
    global $ADDON_NOT_ON_SALE;
    return (!addon_sold($name) && !in_array($name, $ADDON_NOT_ON_SALE, true)) || addon_holds($a, $name) || addon_pro($a);
}
$addons = array('installs' => 0, 'licence' => array(), 'held' => array(), 'kept' => 0, 'was' => array(), 'changes' => array(),
                'moved' => array(), 'on_it' => array(), 'used' => array(), 'refused' => array(), 'market' => array(),
                'reach' => array(), 'audio' => array(), 'c4' => array(), 'c4_local' => 0, 'c4_os2_local' => 0,
                'wifi' => array(), 'history' => array(), 'plans' => array(), 'roomplan' => 0, 'valetudo' => 0,
                'not_on_sale' => $ADDON_NOT_ON_SALE,
                'not_sold' => array_values(array_filter($ADDON_NAMES, function ($n) { return !addon_sold($n); })));
$addon_used_by = array();     // add-on => id => 1: a row in the window said it was used
$addon_seq = array();         // id => day => that row's addons
foreach ($rows as $k => $r) {
    $a = addon_part($r);
    if ($a === null) { continue; }
    list($id, $d) = explode('|', $k, 2);
    $addon_seq[$id][$d] = $a;
    if ($d >= $cutoff) { foreach (addon_words($a, 'used') as $w) { $addon_used_by[$w][$id] = 1; } }
}
foreach ($addon_seq as $id => $seq) {
    ksort($seq);
    $prev = null; $pairs = array();
    foreach ($seq as $a) {
        $now = $a['licence'];
        if ($prev !== null && $prev !== $now) { $pairs[$prev . '>' . $now] = 1; }
        if (isset($a['was']) && is_string($a['was']) && in_array($a['was'], $ADDON_LICENCES, true) && $a['was'] !== $now) { $pairs[$a['was'] . '>' . $now] = 1; }
        $prev = $now;
    }
    foreach ($pairs as $p => $_) { incr($addons['changes'], $p); }
}
$addon_reach = array();       // add-on => id => 1: the house has something the add-on is for
foreach ($latest as $id => $r) {
    $a = addon_part($r);
    if ($a === null) { continue; }
    $addons['installs']++;
    incr($addons['licence'], $a['licence']);
    foreach (as_map(isset($a['held']) ? $a['held'] : null) as $name => $band) {
        if (!in_array($name, $ADDON_NAMES, true) || !is_string($band)) { continue; }
        if (!isset($addons['held'][$name])) { $addons['held'][$name] = array(); }
        incr($addons['held'][$name], $band);
    }
    if (isset($a['kept']) && $a['kept'] === true) { $addons['kept']++; }
    if (isset($a['was']) && is_string($a['was']) && in_array($a['was'], $ADDON_LICENCES, true)) { incr($addons['was'], $a['was'] . '>' . $a['licence']); }
    foreach (addon_words($a, 'moved') as $w) {
        if (!isset($ADDON_MOVED[$w])) { continue; }
        if (!isset($addons['moved'][$w])) { $addons['moved'][$w] = array('installs' => 0, 'holds' => 0, 'pro' => 0, 'into' => $ADDON_MOVED[$w]); }
        $addons['moved'][$w]['installs']++;
        if (addon_holds($a, $ADDON_MOVED[$w])) { $addons['moved'][$w]['holds']++; }
        if (addon_pro($a)) { $addons['moved'][$w]['pro']++; }
    }
    foreach ($ADDON_NAMES as $name) {
        if (!addon_on_it($a, $name)) { continue; }
        incr($addons['on_it'], $name);
        if (isset($addon_used_by[$name][$id])) { incr($addons['used'], $name); }
    }
    $m = as_map(isset($a['market']) ? $a['market'] : null);
    foreach ($ADDON_MARKET as $name => $keys) {
        foreach ($keys as $k) {
            $v = isset($m[$k]) && is_numeric($m[$k]) ? (int)$m[$k] : 0;
            if ($v <= 0) { continue; }
            if (!isset($addons['market'][$k])) { $addons['market'][$k] = array('installs' => 0, 'sum' => 0); }
            $addons['market'][$k]['installs']++;
            $addons['market'][$k]['sum'] += $v;
            $addon_reach[$name][$id] = 1;
        }
    }
    foreach (as_map(isset($m['audio']) ? $m['audio'] : null) as $sys => $v) {
        if (!is_numeric($v) || (int)$v <= 0) { continue; }
        if (!isset($addons['audio'][$sys])) { $addons['audio'][$sys] = array('installs' => 0, 'sum' => 0); }
        $addons['audio'][$sys]['installs']++;
        $addons['audio'][$sys]['sum'] += (int)$v;
        $addon_reach['audio'][$id] = 1;
    }
    if (isset($m['c4']) && is_array($m['c4'])) {
        $os = isset($m['c4']['os']) && is_string($m['c4']['os']) ? $m['c4']['os'] : 'unknown';
        $entry = isset($m['c4']['entry']) && is_string($m['c4']['entry']) ? $m['c4']['entry'] : 'other';
        $local = isset($m['c4']['local']) && $m['c4']['local'] === true;
        incr($addons['c4'], $os . ':' . $entry);
        if ($local) { $addons['c4_local']++; }
        // "OS 2 Local for Control4": OS 2 whose own Control4 entry is not running, or that runs the local-token override.
        if ($os === '2' && ($entry !== 'loaded' || $local)) { $addons['c4_os2_local']++; $addon_reach['c4local'][$id] = 1; }
    }
    if (isset($m['wifi']) && is_string($m['wifi'])) { incr($addons['wifi'], $m['wifi']); $addon_reach['wifi'][$id] = 1; }
    if (isset($m['history']) && is_string($m['history'])) { incr($addons['history'], $m['history']); }
    foreach (addon_words($m, 'plans') as $w) { incr($addons['plans'], $w); $addon_reach['maps'][$id] = 1; }
    foreach (array('roomplan' => 'maps', 'valetudo' => 'vacuum') as $k => $into) {
        if (isset($m[$k]) && $m[$k] === true) { $addons[$k]++; $addon_reach[$into][$id] = 1; }
    }
}
foreach ($addon_reach as $name => $who) {
    $on = 0;
    foreach ($who as $id => $_) { if (addon_on_it(addon_part($latest[$id]), $name)) { $on++; } }
    $addons['reach'][$name] = array('installs' => count($who), 'on_it' => $on);
}
$addon_refused_who = array();
foreach ($ADDON_REFUSAL as $place => $names) {
    foreach ($names as $name) {
        $ev = "addon_offer:$place:$name";
        if (isset($usage_installs[$ev])) { foreach ($usage_installs[$ev] as $id => $_) { $addon_refused_who[$name][$id] = 1; } }
    }
}
foreach ($addon_refused_who as $name => $who) {
    $without = 0;
    foreach ($who as $id => $_) {
        $a = isset($latest[$id]) ? addon_part($latest[$id]) : null;
        if ($a === null || !(addon_holds($a, $name) || addon_pro($a))) { $without++; }
    }
    $addons['refused'][$name] = array('installs' => count($who), 'without' => $without);
}
arsort($addons['licence']); arsort($addons['was']); arsort($addons['changes']);

// ── the per-install table (anonymous: the random id's first 8 chars) ─────────
$table = array();
foreach ($latest as $id => $r) {
    $e = as_map(isset($r['env']) ? $r['env'] : null);
    $h = as_map(isset($r['health']) ? $r['health'] : null);
    $ints = as_map(isset($e['integrations']) ? $e['integrations'] : null);
    $table[] = array(
        'id' => substr($id, 0, 8),
        'first' => isset($first_seen[$id]) ? $first_seen[$id] : null,
        'last' => $latest_day[$id],
        'days' => isset($days_reported[$id]) ? $days_reported[$id] : 0,
        'version' => isset($r['version']) ? $r['version'] : '?',
        'ha' => isset($r['ha_version']) ? $r['ha_version'] : '?',
        'tier' => (isset($r['edition']) ? $r['edition'] : '?') . '/' . (isset($r['tier']) ? $r['tier'] : '?'),
        'scanners' => (int)(isset($e['scanners']) ? $e['scanners'] : 0),
        'floors' => (int)(isset($e['floors']) ? $e['floors'] : 0),
        'rooms' => (int)(isset($e['rooms']) ? $e['rooms'] : 0),
        'maps' => (int)(isset($e['maps']) ? $e['maps'] : 0),
        'cal' => (int)(isset($e['calibration_points']) ? $e['calibration_points'] : 0),
        'irks' => (int)(isset($e['irks']) ? $e['irks'] : 0),
        'irks_resolving' => (int)(isset($h['irk_devices_resolving']) ? $h['irk_devices_resolving'] : 0),
        'objects' => (int)(isset($e['objects_total']) ? $e['objects_total'] : 0),
        'identified' => (int)(isset($e['objects_identified']) ? $e['objects_identified'] : 0),
        'bermuda' => (int)(isset($ints['bermuda']) ? $ints['bermuda'] : 0) > 0,
        'pbd' => (int)(isset($ints['private_ble_device']) ? $ints['private_ble_device'] : 0),
        'uptime' => isset($h['uptime']) ? $h['uptime'] : '?',
        'stage' => setup_stage($r),
        'age' => isset($first_age[$id]) ? $first_age[$id] : null,
        'flags' => $r['_bad'],
    );
}
usort($table, function ($a, $b) { return strcmp($b['last'], $a['last']) ?: strcmp($b['first'], $a['first']); });

// ── new installs (all history: the ledger's first/last/days) ─────────────────
// By the week each install first reported: how many, how many were really
// new (env.install_age said under a week in the first report; older PadSpan
// does not send it), still reporting (a report in the last 2 days), reached
// day 7 / day 30 (of those old enough), one report only. Then the furthest
// setup step of the last 30 days' new installs, and the ones gone quiet.
function setup_stage($r) {
    $e = isset($r['env']) && is_array($r['env']) ? $r['env'] : array();
    $stage = 'none';
    foreach (array('map' => 'maps', 'rooms' => 'rooms', 'receivers' => 'scanner_positions', 'calibrated' => 'calibration_points') as $w => $k) {
        if ((int)(isset($e[$k]) ? $e[$k] : 0) > 0) { $stage = $w; }
    }
    return $stage;
}
function day_diff($a, $b) { return (int)round((strtotime($b . ' 00:00:00 UTC') - strtotime($a . ' 00:00:00 UTC')) / 86400); }
$utc_today = gmdate('Y-m-d');
$new_weeks = array(); $new_stages = array('still' => array(), 'quiet' => array()); $new_quiet = array();
foreach (array('none', 'map', 'rooms', 'receivers', 'calibrated') as $w) { $new_stages['still'][$w] = 0; $new_stages['quiet'][$w] = 0; }
foreach ($first_seen as $id => $fd) {
    if (!$fd) { continue; }
    $ld = isset($last_seen[$id]) ? $last_seen[$id] : $fd;
    $n_days = isset($days_reported[$id]) ? (int)$days_reported[$id] : 1;
    $age_d = day_diff($fd, $utc_today); $span = day_diff($fd, $ld); $quiet_d = day_diff($ld, $utc_today);
    $wk = gmdate('Y-m-d', strtotime($fd . ' 00:00:00 UTC') - ((int)gmdate('N', strtotime($fd . ' 00:00:00 UTC')) - 1) * 86400);
    if (!isset($new_weeks[$wk])) {
        $new_weeks[$wk] = array('week' => $wk, 'new' => 0, 'really_new' => 0, 'age_known' => 0, 'still' => 0,
                                'd7' => 0, 'd7_of' => 0, 'd30' => 0, 'd30_of' => 0, 'one' => 0);
    }
    $w = &$new_weeks[$wk];
    $w['new']++;
    $age = isset($first_age[$id]) ? $first_age[$id] : null;
    if ($age !== null) { $w['age_known']++; if ($age === 'lt1d' || $age === '1_7d') { $w['really_new']++; } }
    if ($quiet_d <= 2) { $w['still']++; }
    if ($age_d >= 7) { $w['d7_of']++; if ($span >= 7) { $w['d7']++; } }
    if ($age_d >= 30) { $w['d30_of']++; if ($span >= 30) { $w['d30']++; } }
    if ($n_days <= 1) { $w['one']++; }
    unset($w);
    $stage = isset($latest[$id]) ? setup_stage($latest[$id]) : null;
    if ($age_d <= 30 && $stage !== null) { $new_stages[$quiet_d <= 2 ? 'still' : 'quiet'][$stage]++; }
    if ($age_d <= 60 && $quiet_d > 7) {
        $new_quiet[] = array('id' => substr($id, 0, 8), 'first' => $fd, 'last' => $ld, 'days' => $n_days,
                             'version' => isset($latest[$id]['version']) ? $latest[$id]['version'] : '?',
                             'stage' => $stage === null ? '?' : $stage, 'age' => $age);
    }
}
ksort($new_weeks);
usort($new_quiet, function ($a, $b) { return strcmp($b['first'], $a['first']); });
$new_installs = array('weeks' => array_values($new_weeks), 'stages' => $new_stages, 'quiet' => array_slice($new_quiet, 0, 40));

$out = array(
    'ok' => true,
    'generated' => gmdate('c'),
    'window_days' => $WINDOW_DAYS,
    'active_days' => $ACTIVE_DAYS,
    'lapsed_days' => $LAPSED_DAYS,
    'spool_first_day' => $spool_first_day,
    'installs' => $installs,
    'pings' => $ping,
    'per_day' => array_values($per_day),
    'dist' => $dist,
    'env_sum' => $env_sum,
    'integrations' => $integrations,
    'scanner_kinds' => $scanner_kinds,
    'scan_modes' => $scan_modes,
    'scan_modes_requested' => $scan_modes_requested,
    'scan_mode_installs' => $scan_mode_installs,
    'features' => $features,
    'overview' => $overview,
    'screen_up' => $screen_up,
    'ai' => $ai,
    'stairs' => $stairs,
    'fixes' => $fixes,
    'flags' => $flags,
    'identity' => $identity,
    'geometry' => $geometry,
    'adoption' => $adoption,
    'type_override_kinds' => $type_override_kinds,
    'usage' => $usage_out,
    'tabs' => $tabs_out,
    'ui_errors' => $ui_errors,
    'errors' => $errors_out,
    'table' => $table,
    'new_installs' => $new_installs,
    'addons' => $addons,
    'fields' => $fields,
);
$json = json_encode($out, JSON_UNESCAPED_SLASHES);
@file_put_contents($CACHE, $json, LOCK_EX);
echo $json;
