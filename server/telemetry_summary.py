#!/usr/bin/env python3
"""Turn the telemetry JSONL files into the answers the reports exist for.

    python telemetry_summary.py /path/to/telemetry [--days 30] [--exclude-install-id ID] [--tips-out FILE] [--channel stable|beta]

Prints: installs by channel (stable or beta, --channel keeps one), version / edition / tier / HA; environment distributions
(scanners, floors, rooms, lights, IRKs, integrations); which features are on
in how many installs; which tabs and tools are used and how much; how well
the Apple Find My (AirTag) tools follow tags, where they run; how each kind of
phone is followed (an iPhone's key, the Companion app, an address, GPS only) and
how well each way works (health.phones); power teams and
every house's colour bulbs by brand (Hue and the rest); rooms and walls for the radio (the innermost room, decks and
patios outdoors, the walls' learnt correction: installs with each on, their days and verdicts, each class's correction
in bands, and the walls by kind, rooms drawn inside another and outdoor rooms the houses have); the add-ons (licences,
keys and their time left, offers to purchases, use, who could buy each); how many houses keep
one screen on PadSpan 90% of the day or more; the feature tips (each shown, followed,
put off, dismissed, its feature used after, tips turned off; and each tip's feature in use among the installs that
have it, the ranking --tips-out writes for server/version.php); a room scan correcting its plan
(its use, corrections made and undone, how far off in bands); the drawn house's shape in positioning (floor loss
where a floor is, rooms' raises and devices' heights, the stairs between floors: installs with each on, what their
own test said, the stairs gate's decisions); the rooms you can walk between (links by kind, derived or the owner's,
the house's own test of them, moves they held back, the owner's changes); parked things outside shown as Outside
(installs with it on, things moved); load and
hardware (installs by board / CPUs / RAM, and per class how hard Home
Assistant works and how many installs max out — Raspberry Pi classes
first); health signals (crypto ok, callback alive, IRKs resolving anywhere,
outside attribution firing); and WARNING/ERROR counts by module across the fleet —
the "what is broken in houses I cannot see" list, sorted by installs affected.

The environment, switches and health are each install's last report (one
row per install per day, the last of the day winning). Usage and WARNING/ERROR
counts are summed over EVERY report: each accepted send takes the counters
with it, so a second send the same day ("Send a report now") carries only what
came after the first, and keeping one of the two lost the other's counts. The
installs beside them are the installs whose reports carried them, any report.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path


# env fields shown as a distribution, with their bucket edges.
_ENV_BUCKETS = (("scanners", [1, 2, 4, 8, 16, 32]), ("floors", [1, 2, 3, 5]), ("rooms", [3, 6, 12, 24, 48]),
                ("placed_lights", [0, 5, 20, 60]), ("walls", [0, 5, 20]), ("irks", [0, 1, 3]),
                ("calibration_points", [0, 20, 100, 500]), ("objects_total", [10, 50, 200, 1000, 5000]))


def _well_formed(r) -> bool:
    """The shapes this summary reads. The receiver checks top-level keys, not
    types, so a stored report is untrusted input: one that is not what
    PadSpan sends is skipped rather than taking the whole summary down."""
    if not isinstance(r, dict):
        return False
    if not all(isinstance(r.get(k) or "", str) for k in ("install_id", "day", "version", "edition", "tier", "ha_version",
                                                         "country", "language")):
        return False
    if not all(isinstance(r.get(k) or {}, dict) for k in ("env", "features", "usage", "health", "errors")):
        return False
    env, health = r.get("env") or {}, r.get("health") or {}
    num = (int, float)
    findmy = env.get("findmy") or {}
    return (all(isinstance(v, num) for k in ("usage", "errors") for v in (r.get(k) or {}).values())
            and all(isinstance(env.get(k) or 0, num) for k, _ in _ENV_BUCKETS)
            and all(isinstance(env.get(k) or {}, dict) for k in ("integrations", "hw", "findmy"))
            and all(isinstance(findmy.get(k) or {}, dict)
                    and all(isinstance(c, num) for c in (findmy.get(k) or {}).values())
                    for k in ("on_air", "separated", "tracked"))
            and all(isinstance(findmy.get(k) or 0, num) for k in ("tracked_live", "tracked_carried"))
            and isinstance(health.get("perf") or {}, dict)
            and isinstance(health.get("runs") or {}, dict))


def load(dirpath: Path, days: int) -> tuple[dict[tuple[str, str], dict], list[dict]]:
    """(the last report per (install, day), every report)."""
    cutoff = date.today() - timedelta(days=days)
    rows: dict[tuple[str, str], dict] = {}
    reports: list[dict] = []
    for f in sorted(dirpath.glob("*.jsonl")):
        try:
            d = date.fromisoformat(f.stem)
        except ValueError:
            continue
        if d < cutoff:
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            r = rec.get("report") if isinstance(rec, dict) else None
            if not _well_formed(r):
                continue
            iid = r.get("install_id")
            if iid:
                rows[(iid, rec.get("recv_day", f.stem))] = r
                reports.append(r)
    return rows, reports


def _bucket(v: int, edges: list[int]) -> str:
    for e in edges:
        if v <= e:
            return f"<= {e}"
    return f"> {edges[-1]}"


# env.hw.board values that are a Raspberry Pi (Yellow carries a Compute
# Module) — the class the load section exists to watch for max-outs.
_PI_BOARDS = frozenset({"rpi2", "rpi3", "rpi4", "rpi5", "rpi_other", "yellow"})
# health.perf.over keys, as the section prints them (telemetry.PERF_OVER).
_OVER_LABELS = (("load", "load > 1/CPU"), ("cpu", "HA > 90% core"), ("mem", "mem < 10% free"),
                ("lag", "loop lag > 1 s"))


def _perf_stat(r: dict, metric: str, stat: str) -> float | None:
    perf = (r.get("health") or {}).get("perf")
    m = perf.get(metric) if isinstance(perf, dict) else None
    v = m.get(stat) if isinstance(m, dict) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _perf_samples(r: dict) -> int:
    perf = (r.get("health") or {}).get("perf")
    try:
        return int(perf.get("samples") or 0) if isinstance(perf, dict) else -1
    except (TypeError, ValueError):
        return 0


def _spread(vals: list[float]) -> str:
    """Across install-days: median, 90th percentile, max."""
    if not vals:
        return "not reported"
    s = sorted(vals)
    med = s[(len(s) - 1) // 2]
    p90 = s[max(0, -(-9 * len(s) // 10) - 1)]
    return f"median {med:<6g} p90 {p90:<6g} max {s[-1]:<6g} ({len(s)} install-days)"


def load_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """Load and hardware (env.hw / health.perf): which machines PadSpan runs
    on, and how hard each class of them works — Raspberry Pi classes first,
    marked [Pi], because a feature that costs nothing on a VM can max a
    board out. Per class: the spread over install-days of each day's p95,
    and how many installs hit each max-out limit at all in the window.
    An install whose last report has no env.hw is from before these fields
    and counted as "not reported", never as an idle machine."""
    out = ["Load and hardware (env.hw / health.perf)"]
    cls_of: dict[str, str] = {}
    pi: set[str] = set()
    by: dict[str, Counter] = {k: Counter() for k in ("board", "install", "arch", "cpus", "ram")}
    for iid, r in latest.items():
        hw = (r.get("env") or {}).get("hw")
        if not isinstance(hw, dict):
            continue
        for k in by:
            by[k][str(hw.get(k, "unknown"))] += 1
        # str(): a report is untrusted input — a list here must not crash the summary.
        cls = f"{str(hw.get('board', 'unknown'))} / {str(hw.get('cpus', '?'))} cpu / {str(hw.get('ram', 'unknown'))} RAM"
        cls_of[iid] = cls
        if str(hw.get("board")) in _PI_BOARDS:
            pi.add(cls)
    n = len(latest)
    out.append(f"  {'installs reporting hardware':<36} {len(cls_of):>7}  / {n}"
               f"  ({n - len(cls_of)} not reported: older builds)")
    if not cls_of:
        return out
    for k, title in (("board", "board"), ("install", "installation"), ("arch", "arch"), ("cpus", "CPUs"),
                     ("ram", "RAM (up to)")):
        out.append(f"  by {title}: " + ", ".join(
            f"{'[Pi] ' if k == 'board' and v in _PI_BOARDS else ''}{v} {c}" for v, c in by[k].most_common()))
    # One report per install-day — the one that covered most of the day (a
    # second "Send a report now" the same day carries only minutes) — and,
    # over every report, which installs hit a limit at all.
    best: dict[tuple[str, str], dict] = {}
    hit: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for r in reports:
        iid = r.get("install_id")
        if iid not in cls_of or _perf_samples(r) < 0:
            continue
        key = (iid, str(r.get("day") or ""))
        if key not in best or _perf_samples(r) > _perf_samples(best[key]):
            best[key] = r
        over = ((r.get("health") or {}).get("perf") or {}).get("over")
        for k, c in (over.items() if isinstance(over, dict) else ()):
            if isinstance(c, (int, float)) and c > 0:
                hit[cls_of[iid]][k].add(iid)
    days: dict[str, list[dict]] = defaultdict(list)
    for (iid, _day), r in best.items():
        days[cls_of[iid]].append(r)
    installs = Counter(cls_of.values())
    for cls in sorted(installs, key=lambda c: (c not in pi, -installs[c], c)):
        out.append(f"  {'[Pi] ' if cls in pi else ''}{cls}: {installs[cls]} installs")
        rs = days.get(cls) or []
        for metric, label in (("cpu_pc", "HA CPU p95 (% of one core)"), ("load_pc", "load per CPU p95 (%)"),
                              ("lag_ms", "loop lag p95 (ms)"), ("snap_ms", "snapshot build p95 (ms)")):
            vals = [v for v in (_perf_stat(r, metric, "p95") for r in rs) if v is not None]
            out.append(f"      {label:<30} {_spread(vals)}")
        out.append("      max-outs (installs that hit it): " + ", ".join(
            f"{lbl} {len(hit[cls].get(k, ()))}/{installs[cls]}" for k, lbl in _OVER_LABELS))
    return out


_RAM_ORDER = {"1g": 0, "2g": 1, "4g": 2, "8g": 3, "16g": 4, "16g+": 5}
_CAPS = (2000, 5000, 10000)


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def temp_section(latest: dict[str, dict]) -> list[str]:
    """How HA keeps placed temperature/humidity readouts fresh (env.temp_fresh,
    0.38.126+): readings under an hour old by each of HA's clocks, and whether
    the panel's states carry last_reported (usage client_dev:lastrep_*)."""
    out = ["Temperature readouts (placed, latest report per install):"]
    t = Counter()
    age: Counter = Counter()
    installs = 0
    for r in latest.values():
        tf = (r.get("env") or {}).get("temp_fresh")
        if not isinstance(tf, dict) or not _num(tf.get("n")):
            continue
        installs += 1
        for k in ("n", "changed", "updated", "reported", "has_lr"):
            t[k] += int(_num(tf.get(k)) or 0)
        for k, v in (tf.get("age") or {}).items():
            age[k] += int(_num(v) or 0)
    if not installs:
        return out + ["  none yet"]
    n = t["n"]
    pct = lambda k: f"{t[k]} ({round(100 * t[k] / n)}%)"
    out.append(f"  {installs} installs, {n} readouts; fresh under an hour by last_changed {pct('changed')},"
               f" last_updated {pct('updated')}, last_reported {pct('reported')}")
    out.append(f"  states with last_reported: {pct('has_lr')}; newest report: "
               + ", ".join(f"{k} {age[k]}" for k in ("lt5m", "5_15m", "15_60m", "1_6h", "6h_up") if age[k]))
    lr = Counter()
    for r in latest.values():
        for k, c in (r.get("usage") or {}).items():
            if str(k) in ("client_dev:lastrep_yes", "client_dev:lastrep_no"):
                lr[str(k).split("_")[-1]] += int(_num(c) or 0)
    out.append(f"  panels seeing last_reported (page loads): yes {lr['yes']}, no {lr['no']}"
               + ("  <- the panel falls back to last_updated: steady rooms still go stale" if lr["no"] else ""))
    return out


def memory_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """What deciding the low-memory version takes (2026-10-05): per
    install, smallest machines first — what PadSpan holds and what it costs
    (health.perf), whether Home Assistant crashed (health.runs), and what a
    forced object cap would leave; then Home Assistant's load by the view on
    screen, and how smoothly each kind of screen draws the Atlas and the 3D
    house (client_* usage events). An install whose last report carries none
    of it is from before these fields and is counted, not shown."""
    out = ["Memory and the low-memory switch (health.perf PadSpan figures, health.runs, client_* events)"]
    rows = []
    for iid, r in latest.items():
        health = r.get("health") or {}
        perf = health.get("perf") if isinstance(health.get("perf"), dict) else {}
        runs = health.get("runs") if isinstance(health.get("runs"), dict) else {}
        if "objects_n" not in perf and not runs:
            continue
        hw = (r.get("env") or {}).get("hw") or {}
        hw = hw if isinstance(hw, dict) else {}
        rows.append((iid, r, perf, runs, hw))
    n = len(latest)
    out.append(f"  {'installs reporting memory figures':<36} {len(rows):>7}  / {n}"
               f"  ({n - len(rows)} not reported: older builds)")

    def mx(r, metric):
        return _perf_stat(r, metric, "max")

    def ram_key(row):
        ram = str(row[4].get("ram", "unknown"))
        unclean = _num(row[3].get("unclean")) or 0
        return (_RAM_ORDER.get(ram, 9), -unclean, row[0])

    for iid, r, perf, runs, hw in sorted(rows, key=ram_key):
        env = r.get("env") or {}
        cls = f"{str(hw.get('board', '?'))}/{str(hw.get('ram', '?'))}"
        objs = _num(runs.get("objects_n")) or mx(r, "objects_n")
        hist_mb, ble_mb, snap_mb = mx(r, "history_mb"), mx(r, "ble_mb"), mx(r, "snap_held_mb")
        held = sum(v for v in (hist_mb, ble_mb, snap_mb) if v is not None)
        rss = _num(runs.get("rss_mb")) or mx(r, "rss_mb")
        avail = _num(runs.get("mem_avail_pc"))
        if avail is None:
            avail = _perf_stat(r, "mem_avail_pc", "min")
        out.append(f"  [{cls}] {iid[:8]} v{str(r.get('version'))}: objects max {objs if objs is not None else '-'}"
                   f", history {mx(r, 'history_n') or '-'} x {_perf_stat(r, 'obj_kb', 'p50') or '-'} KB"
                   f" = {hist_mb or '-'} MB, Bluetooth cache {mx(r, 'ble_addrs_n') or '-'} addrs {ble_mb or '-'} MB"
                   f", snapshot {snap_mb or '-'} MB held / {mx(r, 'snap_json_mb') or '-'} MB JSON"
                   f" x {_perf_stat(r, 'snap_req_per_h', 'p50') or '-'}/h"
                   # A big crowd (#91): old strangers the update leaves out.
                   + (f", strangers held back max {mx(r, 'objects_held_n'):g}"
                      if mx(r, "objects_held_n") is not None else ""))
        out.append(f"      HA memory max {rss or '-'} MB, memory available min {avail if avail is not None else '-'}%"
                   f", swap max {_num(runs.get('swap_mb')) or mx(r, 'swap_mb') or '-'} MB"
                   f" | starts {_num(runs.get('starts')) or 0:g}, unclean {_num(runs.get('unclean')) or 0:g}"
                   f" | new addrs {_perf_stat(r, 'ble_new_per_h', 'p50') or '-'}/h"
                   f", not heard 15 min {_perf_stat(r, 'ble_old_pc', 'p50') or '-'}%"
                   f" | history {str(env.get('object_history_days', '?'))} d")
        if objs and held:
            per = held / objs
            caps = ", ".join(f"{c // 1000}k: ~{per * min(c, objs):.0f} MB (frees ~{held - per * min(c, objs):.0f})"
                             for c in _CAPS)
            out.append(f"      PadSpan objects hold ~{held:.0f} MB ({per * 1024:.1f} KB each, all stores); capped at {caps}")
    # Home Assistant by the view on screen, across the latest reports.
    out.append("  Home Assistant by view on screen (median across installs of each day's figure):")
    for v in ("none", "other", "atlas", "sim"):
        cpu = [x for x in (_perf_stat(r, f"{v}_cpu_pc", "p95") for _i, r, *_ in rows) if x is not None]
        lag = [x for x in (_perf_stat(r, f"{v}_lag_ms", "p95") for _i, r, *_ in rows) if x is not None]
        rss = [x for x in (_perf_stat(r, f"{v}_rss_mb", "max") for _i, r, *_ in rows) if x is not None]
        mins = sum(int(x) for x in (_perf_stat(r, f"{v}_cpu_pc", "n") for _i, r, *_ in rows) if x is not None)

        def med(xs):
            return f"{sorted(xs)[(len(xs) - 1) // 2]:g}" if xs else "-"
        out.append(f"    {v:<6} HA CPU p95 {med(cpu):>6}%  loop lag p95 {med(lag):>7} ms  HA memory max {med(rss):>6} MB"
                   f"  ({len(cpu)} installs, {mins} min)")
    # The screens: frame rate and heap by view, device classes — summed counts.
    fps: dict[str, Counter] = defaultdict(Counter)
    heap: dict[str, Counter] = defaultdict(Counter)
    dev: Counter = Counter()
    for r in reports:
        for k, c in (r.get("usage") or {}).items():
            c = _num(c)
            if c is None:
                continue
            parts = str(k).split(":")
            if parts[0] == "client_fps" and len(parts) == 3:
                fps[parts[1]][parts[2]] += int(c)
            elif parts[0] == "client_heap" and len(parts) == 3:
                heap[parts[1]][parts[2]] += int(c)
            elif parts[0] == "client_dev" and len(parts) == 2:
                dev[parts[1]] += int(c)
    out.append("  Screens: minutes by frame rate and by browser memory, per view (all reports in the window):")
    for v in ("atlas", "sim", "other"):
        out.append(f"    {v:<6} fps " + (", ".join(f"{b} {fps[v][b]}" for b in ("lt10", "10_24", "24_45", "45up")
                                               if fps[v][b]) or "-")
                   + " | heap " + (", ".join(f"{b} {heap[v][b]}" for b in ("lt128m", "128_256m", "256_512m",
                                                                             "512m_1g", "1g_up") if heap[v][b]) or "-"))
    out.append("    device classes (page loads): " + (", ".join(f"{k} {v}" for k, v in sorted(dev.items())) or "-"))
    return out


# The graphics review's words (2026-12-22, decision D4; telemetry.py CLIENT_PAGES, CLIENT_BUSY, GFX_FIX_EVENTS):
# frame rate and the main thread's busy share by the page on screen (minutes), the browsers' engines and graphics
# chip families (page loads), and the fix counters. client_fps (above) keeps its three classes.
_GFX_PAGES = ("overview_house", "overview_flat", "overview_grid", "purelive", "training", "traceback", "calibration",
              "atlas_flat", "atlas_3d", "mapping", "other")
_GFX_FPS = ("lt10", "10_24", "24_45", "45up")
_GFX_BUSY = ("lt10", "10_30", "30_60", "60up")
# Each fix counter's family, said in words: the word's first part (and the rest is its bucket).
_GFX_FIX = (("overview_live:", "a poll moved a marker on this live map (page loads)"),
            ("ui_error_kind:patch", "a live map's poll update threw and was caught (dots stood still)"),
            ("atlas_poll:", "the Atlas's poll, each minute's median (look:ms)"),
            ("client_load:", "navigation to first drawing (page:s)"),
            ("house3d_context_restored", "3D graphics given back after the browser took them"),
            ("house3d_retry:", "3D retries made by themselves (after:result)"),
            ("house3d_rest:", "a wall back home by itself with its bars shown again (page loads)"),
            ("reading_reported:", "a steady temperature or humidity shown because its sensor reported (page loads)"),
            ("house3d_fallback:load", "3D house files failed to load (error is then the guard alone)"),
            ("house3d_frame:", "3D median frame per drawing run (ms)"),
            ("house3d_quality:", "what Auto chose for 3D"),
            ("house3d_rebuild:", "3D full rebuild, longest block (ms)"),
            ("house3d_ambient:", "3D moving things, how long a run lasted (kind:min)"))


def graphics_section(reports: list[dict]) -> list[str]:
    """Which page is slow, on which engine and graphics chip family, and
    whether the graphics fixes did their work (summed over every report)."""
    fps: dict[str, Counter] = defaultdict(Counter)
    busy: dict[str, Counter] = defaultdict(Counter)
    dev: Counter = Counter()
    fix: Counter = Counter()
    ins: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, c in (r.get("usage") or {}).items():
            c = _num(c)
            if c is None:
                continue
            k = str(k)
            parts = k.split(":")
            if parts[0] == "client_fps_view" and len(parts) == 3:
                fps[parts[1]][parts[2]] += int(c)
            elif parts[0] == "client_busy" and len(parts) == 3:
                busy[parts[1]][parts[2]] += int(c)
            elif parts[0] == "client_dev" and len(parts) == 2 and parts[1].startswith(("engine_", "gpu_")):
                dev[parts[1]] += int(c)
            elif k.startswith(tuple(w for w, _ in _GFX_FIX)):
                fix[k] += int(c)
                ins[k].add(r.get("install_id"))
    out = ["Graphics: minutes by frame rate and by main-thread busy share, per page (all reports in the window):"]
    pages = [p for p in _GFX_PAGES if fps[p] or busy[p]] + sorted(p for p in set(fps) | set(busy) if p not in _GFX_PAGES)
    for p in pages:
        out.append(f"  {p:<15} fps " + (", ".join(f"{b} {fps[p][b]}" for b in _GFX_FPS if fps[p][b]) or "-")
                   + " | busy " + (", ".join(f"{b}% {busy[p][b]}" for b in _GFX_BUSY if busy[p][b]) or "-"))
    if not pages:
        out.append("  none yet")
    for head, pre in (("engines", "engine_"), ("graphics chips", "gpu_")):
        out.append(f"  {head} (page loads): " + (", ".join(f"{k[len(pre):]} {v}" for k, v in sorted(dev.items())
                                                           if k.startswith(pre)) or "-"))
    out.append("  fixes (count, installs):")
    for pre, said in _GFX_FIX:
        rows = sorted((k, v) for k, v in fix.items() if k.startswith(pre))
        if rows:
            out.append(f"    {said}")
            out.extend(f"      {k:<40} {v:>7}  {len(ins[k]):>4} installs" for k, v in rows)
    if not fix:
        out.append("    none yet")
    return out


def snapshot_section(latest: dict[str, dict]) -> list[str]:
    """Where each slow install's snapshot build goes (health.perf snap_*):
    the phases, and inside "ha" its CPU time and its three parts (0.38.133+).
    "ha" CPU far below "ha" wall time: the process starved by other threads,
    not PadSpan's own work."""
    out = ["Snapshot build, slowest installs (ms; p50/p95):"]
    rows = []
    for iid, r in latest.items():
        p95 = _perf_stat(r, "snap_ms", "p95")
        if p95 is None or _perf_stat(r, "snap_ha_ms", "p50") is None:
            continue
        rows.append((p95, iid, r))
    if not rows:
        return out + ["  none with phases yet"]
    pp = lambda r, m: "/".join(f"{v:g}" if v is not None else "-" for v in
                               (_perf_stat(r, m, "p50"), _perf_stat(r, m, "p95")))
    for p95, iid, r in sorted(rows, key=lambda x: -x[0])[:12]:
        hw = (r.get("env") or {}).get("hw") or {}
        line = (f"  {iid[:8]} v{r.get('version')} {hw.get('board', '?')}/{hw.get('cpus', '?')}cpu"
                f" build p95 {p95:g} | ble {pp(r, 'snap_ble_ms')} ha {pp(r, 'snap_ha_ms')}"
                f" objects {pp(r, 'snap_objects_ms')} enrich {pp(r, 'snap_enrich_ms')}")
        if _perf_stat(r, "snap_loop_ms", "p50") is not None:
            line += f" on the loop {pp(r, 'snap_loop_ms')}"
        if _perf_stat(r, "snap_ha_cpu_ms", "p50") is not None:
            line += (f" || ha cpu {pp(r, 'snap_ha_cpu_ms')}: areas {pp(r, 'snap_ha_areas_ms')}"
                     f" tags {pp(r, 'snap_ha_tags_ms')} radios {pp(r, 'snap_ha_radios_ms')}")
        st = _perf_stat(r, "ha_states_n", "max")
        line += f" | states {st:g}" if st is not None else ""
        for label, m in (("devices", "ha_devices_n"), ("entity rows", "ha_entities_n"), ("same-name max", "dev_same_name_max")):
            v = _perf_stat(r, m, "max")
            line += f" {label} {v:g}" if v is not None else ""
        out.append(line)
    return out


def steadiness_section(latest: dict[str, dict]) -> list[str]:
    """How steady identified objects sit (health.perf pos_*, 0.38.133+): room
    changes per object per hour, the share of polls with no room, and how
    many receivers hear each one."""
    out = ["Positioning steadiness (identified objects, latest report per install):"]
    chg, unk, heard = [], [], []
    for r in latest.values():
        n = _perf_stat(r, "pos_objects_n", "p50")
        if not n:
            continue
        c = _perf_stat(r, "pos_room_changes", "per_h")
        chg.append(round((c or 0) / n, 2))
        u = _perf_stat(r, "pos_unknown_pc", "p50")
        if u is not None:
            unk.append(u)
        hd = _perf_stat(r, "pos_heard_n", "p50")
        if hd is not None:
            heard.append(hd)
    if not chg:
        return out + ["  none yet"]
    out.append(f"  room changes per object per hour  {_spread(chg)}")
    out.append(f"  share with no room (%)            {_spread(unk)}")
    out.append(f"  receivers hearing each            {_spread(heard)}")
    return out


def receivers_section(latest: dict[str, dict]) -> list[str]:
    """Receivers by kind, and where their one name comes from (env.scanner_names, 0.38.133+)."""
    kinds: Counter = Counter()
    names: Counter = Counter()
    for r in latest.values():
        env = r.get("env") or {}
        for k, v in (env.get("scanner_kinds") or {}).items():
            kinds[k] += int(_num(v) or 0)
        for k, v in (env.get("scanner_names") or {}).items():
            names[k] += int(_num(v) or 0)
    out = ["Receivers (latest report per install):"]
    out.append("  by kind: " + (", ".join(f"{k} {v}" for k, v in kinds.most_common()) or "-"))
    out.append("  name from: " + (", ".join(f"{k} {v}" for k, v in names.most_common()) or "none yet")
               + ("  <- receivers known only by a MAC" if names.get("source") else ""))
    return out


def setup_section(latest: dict[str, dict]) -> list[str]:
    """How far setup got: installs past each step, from env counts."""
    steps = (("a map", "maps"), ("receivers placed", "scanner_positions"), ("rooms", "rooms"),
             ("walls", "walls"), ("calibrated", "calibration_points"), ("an IRK", "irks"),
             ("lights placed (Atlas)", "placed_lights"))
    n = len(latest)
    out = [f"Setup reached (installs with at least one, of {n}):"]
    for label, key in steps:
        k = sum(1 for r in latest.values() if (_num((r.get("env") or {}).get(key)) or 0) > 0)
        out.append(f"  {label:<26} {k:>4}  ({100 * k // max(1, n)}%)")
    return out


def occupancy_section(latest: dict[str, dict]) -> list[str]:
    """Occupancy estimates (health.perf occ_*, 0.38.133+): Unknown phones each
    counts, and its usual confidence."""
    out = ["Occupancy estimates (latest report per install):"]
    unk, peak, conf = [], [], Counter()
    for r in latest.values():
        u = _perf_stat(r, "occ_unknown_n", "p50")
        if u is None:
            continue
        unk.append(u)
        peak.append(_perf_stat(r, "occ_unknown_n", "max") or 0)
        c = _perf_stat(r, "occ_conf", "p50")
        conf[{0: "low", 1: "medium", 2: "high"}.get(int(round(c or 0)), "low")] += 1
    if not unk:
        return out + ["  none yet"]
    out.append(f"  Unknown phones, usual    {_spread(unk)}")
    out.append(f"  Unknown phones, most     {_spread(peak)}")
    out.append("  usual confidence: " + ", ".join(f"{k} {conf[k]}" for k in ("low", "medium", "high")))
    return out


# How far setup got, in the order the Getting started card walks it.
_STAGES = (("map", "maps"), ("rooms", "rooms"), ("receivers", "scanner_positions"), ("calibrated", "calibration_points"))
_STAGE_WORDS = ("none",) + tuple(w for w, _ in _STAGES)
# env.install_age (0.38.173+): days since this install was first seen, as a word.
_NEW_AGES = frozenset({"lt1d", "1_7d"})


def stage_of(r: dict) -> str:
    """The furthest setup step a report shows: none, map, rooms, receivers, calibrated."""
    env = r.get("env") or {}
    stage = "none"
    for word, key in _STAGES:
        if (_num(env.get(key)) or 0) > 0:
            stage = word
    return stage


def new_installs_section(dirpath: Path, today: date) -> list[str]:
    """New installs, by the week they first reported (all history, not the
    --days window): how many, how many were really new (env.install_age in
    their first report; older PadSpan does not send it), how many still
    report, reached day 7 and day 30, sent one report only; then how far the
    last 30 days' new installs got with setup, and the ones that went quiet."""
    rows, _ = load(dirpath, 3650)
    days: dict[str, list[str]] = defaultdict(list)
    by_day: dict[tuple[str, str], dict] = {}
    for (iid, d), r in rows.items():
        days[iid].append(d)
        by_day[(iid, d)] = r
    if not days:
        return ["New installs: no reports"]
    out = ["New installs (by the week each first reported; all history)",
           "  week of      new  really new*  still reporting  reached day 7  reached day 30  one report only"]
    weeks: dict[date, list[tuple]] = defaultdict(list)
    info: dict[str, tuple] = {}
    for iid, ds in days.items():
        ds.sort()
        first, last = date.fromisoformat(ds[0]), date.fromisoformat(ds[-1])
        r0, r1 = by_day[(iid, ds[0])], by_day[(iid, ds[-1])]
        age = (r0.get("env") or {}).get("install_age")
        rec = (first, last, len(ds), age, r1)
        info[iid] = rec
        weeks[first - timedelta(days=first.weekday())].append(rec)

    def frac(hit: int, of: int) -> str:
        return f"{hit}/{of}" if of else "-"
    for wk in sorted(weeks):
        w = weeks[wk]
        known = [x for x in w if x[3]]
        really = frac(sum(1 for x in known if x[3] in _NEW_AGES), len(known))
        still = sum(1 for x in w if (today - x[1]).days <= 2)
        d7 = frac(sum(1 for x in w if (x[1] - x[0]).days >= 7), sum(1 for x in w if (today - x[0]).days >= 7))
        d30 = frac(sum(1 for x in w if (x[1] - x[0]).days >= 30), sum(1 for x in w if (today - x[0]).days >= 30))
        one = sum(1 for x in w if x[2] == 1)
        out.append(f"  {wk}  {len(w):>4}  {really:>11}  {still:>15}  {d7:>13}  {d30:>14}  {one:>15}")
    out.append("  * install_age in the first report said under a week (PadSpan 0.38.173+; '-' before it)")
    out.append("  still reporting = a report in the last 2 days; day 7/30 counts only installs old enough")

    recent = {iid: x for iid, x in info.items() if (today - x[0]).days <= 30}
    out.append("")
    out.append(f"Where the last 30 days' new installs got to ({len(recent)} installs; furthest step in their last report)")
    for label, keep in (("still reporting", lambda x: (today - x[1]).days <= 2),
                        ("gone quiet (> 2 days)", lambda x: (today - x[1]).days > 2)):
        c = Counter(stage_of(x[4]) for x in recent.values() if keep(x))
        out.append(f"  {label:<22} " + ", ".join(f"{w} {c[w]}" for w in _STAGE_WORDS))

    quiet = sorted(((iid, x) for iid, x in info.items() if (today - x[0]).days <= 60 and (today - x[1]).days > 7),
                   key=lambda kv: kv[1][0], reverse=True)
    out.append("")
    out.append(f"New installs that went quiet (first report in the last 60 days, none for 7+ days): {len(quiet)}")
    for iid, (first, last, n, age, r1) in quiet[:25]:
        onb = sorted(k for k in (r1.get("usage") or {}) if k.startswith(("first_room:", "first_cal")))
        out.append(f"  {iid[:8]}  first {first}  last {last}  {n:>3} report(s)  v{r1.get('version') or '?':<9} "
                   f"reached {stage_of(r1):<10} {'age ' + age if age else ''} {' '.join(onb)}".rstrip())
    return out


# env.heard_from: where the person heard about PadSpan, their own
# one-tap answer to an optional question. The words, in the order asked.
_HEARD_WORDS = ("reddit", "youtube", "ha_forum", "forum", "marketplace", "github", "discord", "search", "friend", "other")


def heard_section(latest: dict[str, dict]) -> list[str]:
    """Where installs heard about PadSpan: each install's latest answer, how
    many of those are on a paid or trial tier, and how many were new (their
    install_age under a week) when they last reported. An install that never
    answered is not counted here: the question is optional."""
    said = {iid: (r.get("env") or {}).get("heard_from") for iid, r in latest.items()}
    said = {iid: w for iid, w in said.items() if isinstance(w, str) and w in _HEARD_WORDS}
    out = [f"Where they heard about PadSpan ({len(said)} of {len(latest)} installs answered; their own answer, optional)"]
    if not said:
        return out + ["  no answers yet (optional, asked once after the opt-in)"]
    out.append("  answer         installs   not free   new this week")
    for w in _HEARD_WORDS:
        ids = [iid for iid, x in said.items() if x == w]
        if not ids:
            continue
        paid = sum(1 for iid in ids if str(latest[iid].get("tier") or "free") != "free")
        new = sum(1 for iid in ids if (latest[iid].get("env") or {}).get("install_age") in _NEW_AGES)
        out.append(f"  {w:<13}  {len(ids):>8}   {paid:>8}   {new:>13}")
    return out


# env.purpose (2026-11-26): what the person wants PadSpan for, their answer to the first-run question (or Settings):
# any of these keys (onboarding.PURPOSE_KEYS), the first ticked first. env.purpose_ask: how the question went, only
# from an install that was asked (onboarding.PURPOSE_ASK_WORDS). env.emergency_count: leak, smoke, gas and CO alarms
# placed on the map, only from a house with one.
_PURPOSE_KEYS = ("whole_house", "presence", "plan", "lights")
_PURPOSE_ASK_WORDS = ("due", "done", "skipped")


def purpose_section(latest: dict[str, dict]) -> list[str]:
    """What installs want PadSpan for (each install's latest answer: ticked at all, and ticked first), out of the
    installs that were asked (a new install's first run), and how many houses have an Emergency device on the map,
    with the median count. An answer given in Settings by an install never asked is counted with the answers."""
    asked = {iid: (r.get("env") or {}).get("purpose_ask") for iid, r in latest.items()}
    asked = {iid: w for iid, w in asked.items() if w in _PURPOSE_ASK_WORDS}
    said = {iid: (r.get("env") or {}).get("purpose") for iid, r in latest.items()}
    said = {iid: [k for k in p if k in _PURPOSE_KEYS] for iid, p in said.items() if isinstance(p, list)}
    said = {iid: p for iid, p in said.items() if p}
    skipped = sum(1 for w in asked.values() if w == "skipped")
    waiting = sum(1 for w in asked.values() if w == "due")
    out = [f"What they want PadSpan for ({len(asked)} installs asked: {len(asked) - skipped - waiting} answered, "
           f"{skipped} skipped, {waiting} not yet; {len(said)} installs with an answer)"]
    if not said:
        out.append("  no answers yet (asked once on a new install's first run, or in Settings)")
    else:
        out.append("  answer         ticked   first")
        for k in _PURPOSE_KEYS:
            ticked = sum(1 for p in said.values() if k in p)
            first = sum(1 for p in said.values() if p[0] == k)
            out.append(f"  {k:<13}  {ticked:>6}   {first:>5}")
    counts = sorted(c for c in ((r.get("env") or {}).get("emergency_count") for r in latest.values())
                    if isinstance(c, int) and not isinstance(c, bool) and c > 0)
    out.append(f"  leak, smoke, gas or CO alarms on the map: {len(counts)} of {len(latest)} installs"
               + (f" (median {counts[len(counts) // 2]})" if counts else ""))
    return out


# env.security_ask (2026-12-23): a home that has Enhanced security on with no choice on record (a first run of 0.38.270
# to 0.38.367 turned it on, or a press before presses were recorded) is asked once whether to keep it; how its
# administrator answered (settings_store.SECURITY_ASK_WORDS), only from those homes. Until it answers ("due") nothing
# is hidden in its entities; "kept", or the switch turned on by a press since, hides them (ws_common.entities_hidden).
_SECURITY_ASK_WORDS = ("due", "kept", "off")


def security_ask_section(latest: dict[str, dict]) -> list[str]:
    """Homes asked about Enhanced security, and what their administrators said (each install's latest report):
    answered keep it on (hidden then; features.enhanced_security says whether it still is), turned it off, or not
    answered yet (on, nothing hidden in its entities); beside it how many installs have it on at all."""
    said = [(r.get("env") or {}).get("security_ask") for r in latest.values()]
    said = [w for w in said if w in _SECURITY_ASK_WORDS]
    on = sum(1 for r in latest.values() if (r.get("features") or {}).get("enhanced_security") is True)
    return [f"Enhanced security asked once ({len(said)} installs asked; on in {on} installs):",
            "  " + ", ".join(f"{label} {sum(1 for w in said if w == word)}"
                             for word, label in (("kept", "answered keep it on"), ("off", "turned it off"),
                                                 ("due", "not answered yet, entities not hidden")))]


# env.store: which store keeps the install up to date. env.used_in: how many
# automations and scripts use a PadSpan entity or device. usage.integration_removed:
# the last report of an install deleted with its report on.
_STORE_WORDS = ("marketplace", "hacs", "manual", "unknown")


def _users_band(n: int) -> str:
    return "0" if n <= 0 else "1-2" if n <= 2 else "3-9" if n <= 9 else "10+"


def was_removed(r: dict) -> bool:
    return bool((r.get("usage") or {}).get("integration_removed"))


def context_section(latest: dict[str, dict], removed: set[str]) -> list[str]:
    """Who keeps each install up to date, whether the house leans on PadSpan
    in automations, and which installs said they were removed."""
    live = {iid: r for iid, r in latest.items() if iid not in removed}
    stores = Counter((r.get("env") or {}).get("store") for r in live.values())
    said = sum(stores[w] for w in _STORE_WORDS)
    out = [f"Kept up to date by ({said} of {len(live)} installs say)"]
    out.append("  " + (", ".join(f"{w} {stores[w]}" for w in _STORE_WORDS if stores[w]) or "no install says yet"))
    used = [(r.get("env") or {}).get("used_in") for r in live.values()]
    used = [u for u in used if isinstance(u, dict)]
    out.append(f"Used in automations or scripts ({len(used)} installs say)")
    if used:
        any_use = sum(1 for u in used if (_num(u.get("automations")) or 0) + (_num(u.get("scripts")) or 0) > 0)
        out.append(f"  in at least one automation or script: {any_use} of {len(used)}")
        for key in ("automations", "scripts"):
            c = Counter(_users_band(int(_num(u.get(key)) or 0)) for u in used)
            out.append(f"  {key:<12} " + ", ".join(f"{b}: {c[b]}" for b in ("0", "1-2", "3-9", "10+")))
    else:
        out.append("  no install says yet")
    out.append(f"Removed (deleted from Home Assistant with the report on, and not back since): {len(removed)}")
    for iid in sorted(removed)[:25]:
        r = latest.get(iid) or {}
        out.append(f"  {iid[:8]}  {r.get('day') or '?'}  v{r.get('version') or '?'}")
    return out


# Getting to a map (env.mapping, sent only by a house with a plan whose setup
# isn't finished; the AI helper's design J): the step each is stuck at.
_STUCK_WORDS = ("plan_no_rooms", "rooms_no_receivers", "receivers_no_calibration", "none")
# The helper's funnel, in step order, from the window's usage counts. Piece 1
# counts the Plans tool's walls; the helper's own events join in later pieces.
_MAPPING_FUNNEL = ("plans_tool:opened", "plans_tab:add", "plans_tab:lineup", "plans_tab:rooms", "plans_floor:s1", "plans_floor:s2",
                   "plan_build_stop_ui:no_tabs_off", "plan_build_stop_ui:no_tabs_locked", "plan_build_stop_ui:s1_no_plans",
                   "plan_build_stop_ui:s2_not_placed", "plans_tool_go:measure", "plans_tool_go:helper", "plans_tool_go:settings")
# Let Claude draw your rooms (pieces 2 and 3): the helper's own funnel, in the order a
# person meets it; the words are telemetry.AI_WIZARD_EVENTS' (tests/test_ai_wizard.py).
_WIZ_SURFACES = ("overview", "getting_started", "setup", "maps_wizard", "plans_tool")
_WIZ_STEPS = ("intro", "trial", "connect", "consent", "scale_read", "scale_check", "scale_guided", "floor_pick", "rooms_read",
              "rooms_check", "saved", "next_floor", "handoff")
_WIZ_BANDS = ("0", "1", "2_3", "4_6", "7_12", "gt12")
_WIZARD_FUNNEL = (
    tuple(f"ai_wizard_offered:{s}" for s in _WIZ_SURFACES) + tuple(f"ai_wizard_opened:{s}" for s in _WIZ_SURFACES)
    + tuple(f"ai_wizard_step:{s}" for s in _WIZ_STEPS) + tuple(f"ai_wizard_left:{s}" for s in _WIZ_STEPS)
    + tuple(f"ai_wizard:{k}" for k in ("finished", "dismissed", "snoozed", "came_back", "undone", "area_created", "area_failed",
                                          "with_rooms", "after_undo", "edits_back", "zoomed", "struggled_later", "struggled_left",
                                          "undo_from_setup", "undo_from_settings", "undo_next_again", "undo_next_by_hand"))
    + tuple(f"ai_wizard_fail:{k}" for k in ("no_credit", "unreachable", "out_of_time", "bad_answer", "refusal", "no_media", "daily_cap",
                                             "backup_failed", "changed_since"))
    + tuple(f"ai_wizard_ai:{k}" for k in ("no_ai_task", "not_anthropic", "below_opus_5_5", "unknown_model", "sources_disagree",
                                           "available_unchosen", "ok", "chosen", "check_again", "became_ok"))
    + tuple(f"ai_wizard_link:{k}" for k in ("guide", "console", "ha_add", "ha_anthropic", "ha_areas")) + ("ai_wizard_switch:on",)
    + tuple(f"ai_wizard_check:{k}" for k in ("ok", "no_credit", "unreachable", "no_media", "error", "not_ready"))
    + tuple(f"ai_wizard_scale_notice:{k}" for k in ("shown", "checked", "dismissed", "elsewhere", "reprojected"))
    + tuple(f"ai_wizard_scale_sign:{k}" for k in ("rooms", "printed"))
    + tuple(f"plan_build_rooms_{w}:{b}" for w in ("offered", "saved") for b in _WIZ_BANDS)
    + tuple(f"plan_build_name:{k}" for k in ("area_exact", "area_abbrev", "printed", "typed", "picked_area"))
    + tuple(f"plan_build_unmatched_areas:{b}" for b in _WIZ_BANDS)
    # Pieces 3 and 4: the plan's scale, read off the plan by Claude or by one guided measurement (design J.4).
    + tuple(f"plan_build_scale:{k}" for k in ("printed_checked", "printed_unchecked", "none_found", "guided", "already_set", "reused"))
    + tuple(f"plan_build_scale_check:{k}" for k in ("yes", "corrected", "guided_instead", "looked"))
    + tuple(f"plan_build_scale_taken:{k}" for k in ("measured", "used_reading", "asked_claude"))   # measure first (2026-11-12)
    + tuple(f"plan_build_scale_fix:{k}" for k in ("lt1", "1_3", "3_10", "gt10"))
    + tuple(f"plan_build_scale_axes:{k}" for k in ("two", "one", "none"))
    + tuple(f"plan_build_scale_stretch:{k}" for k in ("lt1", "1_3", "3_10", "gt10"))
    + tuple(f"plan_build_scale_save:{k}" for k in ("done", "already_placed", "points_on_plan", "plan_changed", "no_picture_size", "backup_failed", "floor_unknown"))
    + tuple(f"plan_build_scale_undo:{k}" for k in ("done", "changed_since", "failed"))
    + tuple(f"plan_build_scale_remeasured:{k}" for k in ("lt1", "1_3", "3_10", "gt10")))
# "Put my receivers in their rooms" (Setup's receivers step and the helper's Done, 2026-11-12; telemetry.SETUP_EVENTS).
_RECEIVERS_ROOMS = tuple(f"setup_receivers_rooms:{k}" for k in ("pressed", "undone")) + tuple(f"setup_receivers_placed:{b}" for b in _WIZ_BANDS)
# The "Next: …" buttons from one step to the next (telemetry.SETUP_NEXT, 2026-11-13).
_SETUP_NEXT = tuple(f"setup_next:{s}" for s in ("rooms", "floors", "receivers", "phone", "calibration"))
# Calibration's card for a floor no point can go on (views/calibration.js _noRoomsCard). Its word changed with its
# meaning (2026-12-22): calib_floor_unmeasured, from older versions, is a floor plan with no metre scale yet (a point
# placed on it was refused); calib_floor_no_rooms is a floor with no room on the map of the house, none traced on a
# plan with a scale and no plan with a scale. Never added together: they count different stalls.
_CALIB_FLOOR = (("calib_floor_unmeasured", "older versions: a floor plan with no scale yet"),
                ("calib_floor_no_rooms", "no rooms, and no plan with a scale"))
# "Set this plan's scale now" after Mapping → Upload, and the quiet "No scale yet" line's Measure (telemetry.SCALE_NUDGE_EVENTS).
_PLAN_UPLOAD = (tuple(f"plan_upload:{k}" for k in ("picked", "no_file", "ok", "bad_picture", "too_large", "failed", "sketch", "pdf", "bad_pdf"))
                + tuple(f"wizard_draw:{k}" for k in ("name", "no_room", "kept"))
                + tuple(f"rough_plan:{k}" for k in ("seen", "opened", "have", "scan", "vacuum", "sketch", "blank", "sketch_upload",
                                                    "scan_made", "scan_refused", "blank_made", "blank_refused",
                                                    "walk", "walk_link", "walk_2", "walk_3", "walk_4", "walk_5", "walk_6", "walk_closed", "walk_done", "walk_again",
                                                    "walk_lidar_yes", "walk_lidar_no", "walk_lidar_unknown", "walk_other_ways",
                                                    "phone_first", "phone_first_go", "walk_resumed",
                                                    "scan_refused_size", "scan_refused_unreadable", "scan_refused_not_scan", "scan_refused_empty", "scan_refused_no_unit", "scan_refused_room", "scan_refused_rooms",
                                                    "scan_refused_apart",
                                                    "scan_usdz", "scan_json", "scan_dxf", "scan_room_picked", "scan_room_asked", "scan_room_tie", "scan_unit_slip", "scan_unit_fixed", "scan_walls_1_4", "scan_walls_5_12", "scan_walls_13_30", "scan_walls_gt30",
                                                    "scan_named", "scan_phone", "scan_snap", "scan_room_used",
                                                    "scan_placed", "scan_placed_both", "scan_placed_picked", "scan_unplaced", "scan_size_differs",
                                                    "file", "file_made", "file_easy_floorplan", "file_dxf", "file_floorplanner", "file_doors_scale",
                                                    "file_skipped", "file_levels", "file_refused", "file_refused_size", "file_refused_need_size", "file_unit_slip", "file_unit_fixed",
                                                    "file_refused_unreadable", "file_refused_empty", "file_room_named",
                                                    "file_sc", "file_sc_failed", "file_spatial_context"))
                + tuple(f"plan_carry:{k}" for k in ("offered", "opened", "moved", "dismissed", "refused", "moved_rooms", "moved_receivers", "moved_points", "moved_devices", "moved_walls", "moved_beacons", "moved_zones",
                                                    "held_back_receivers", "moved_furniture"))
                + ("fit_suggest:shown", "fit_suggest:none"))
# "Start with a rough house from your Home Assistant rooms" (telemetry.STARTER_HOUSE_EVENTS, 2026-11-24).
_STARTER_HOUSE = tuple(f"starter_house:{k}" for k in ("offered", "previewed", "nothing", "made", "no_floor", "reshape", "upload", "replaced",
                                                    "rooms_1", "rooms_2_3", "rooms_4_6", "rooms_7_12", "rooms_gt12"))
_SCALE_NUDGE = tuple(f"scale_nudge:{k}" for k in ("shown", "first_end", "both_ends", "typed", "refused", "not_to_scale", "per_axis", "measured_one", "measured_two", "later", "reminder_measure")
                     + tuple(f"via_{d}" for d in ("upload", "setup", "getting_started", "wizard", "reminder", "plans", "stack")))


# A room scan corrects its floor's plan (telemetry.SCAN_CORRECT_EVENTS, 2026-12-20): the panel's words, each once per check
# opened (what the card and the line-up showed, what the owner did there), then the server's on each correction made and
# each Undo, with how far off the plans were in bands. Beside it a room scan's furniture guessed as boxes
# (SCAN_GUESS_EVENTS) and Live Aboard's "graphics switched off" line (HOUSE3D_EVENTS house3d_gfx_off).
_SCAN_CORRECT_WARNINGS = ("poor_match", "stretch", "not_this_room")
_SCAN_CORRECT_REFUSALS = ("not_loaded", "not_ready", "not_scan", "not_the_room", "no_room", "no_plan", "no_scale", "measured", "no_fit", "size", "hand", "hand_size",
                          "hand_empty", "no_map", "close", "no_rooms_used", "which_way", "already", "pick_outline", "backup_failed", "failed",
                          "no_outline")
_SCAN_CORRECT_JS = tuple(f"scan_correct:{w}" for w in (
    "previewed", "way_asked", "way_as_is", "way_turned", *(f"warning_{c}" for c in _SCAN_CORRECT_WARNINGS),
    *(f"refused_{c}" for c in _SCAN_CORRECT_REFUSALS), "check_agrees", "check_differs", "note_shown", "note_hidden",
    "hand_opened", "hand_overlay", "hand_points", "hand_with_plan", "hand_with_robovac", "hand_with_scan", "check_point", "mirror", "room_unticked", "plan_unticked"))
_SCAN_CORRECT_SERVER = tuple(f"scan_correct:{w}" for w in (
    "applied_fit", "applied_points", "applied_overlay", "placed", *(f"anyway_{c}" for c in _SCAN_CORRECT_WARNINGS), "pick_used", "pick_several", "plans_each", "plans_together", "rooms_joint",
    "rooms_1", "rooms_2", "rooms_3up", "size_lt5", "size_5_15", "size_15_30", "size_gt30", "stretch_lt3", "stretch_3_10", "stretch_gt10",
    "match_lt85", "match_85_95", "match_gt95", "miss_lt10", "miss_10_30", "miss_gt30", "undone", "undone_within_day", "undo_refused"))
_SCAN_GUESS = ("scan_guess:scan",) + tuple(f"scan_guess:{k}" for k in ("bed", "table", "chair", "storage", "sofa", "other",
                                                                         "placed", "changed", "removed"))
_GFX_OFF = tuple(f"house3d_gfx_off:{w}" for w in ("shown", "back_auto", "back_tap"))
# A scan's room read from its walls closed across open passages, or left open and why; scans said or found to cover
# several rooms (telemetry.SCAN_OUTLINE_EVENTS, 2026-12-21).
_SCAN_OUTLINE = tuple(f"scan_outline:{w}" for w in ("closed_across", "gaps", "open_gap", "open_stray", "open_walls", "picked_several",
                                                     "placed_several", "whole_floor"))
# Lofts a room scan shows (telemetry.SCAN_LOFTS_EVENTS, 2026-12-21): a Full Dataset ZIP read, lofts found, Keep and Not a loft.
_SCAN_LOFTS = tuple(f"scan_lofts:{w}" for w in (
    "dataset", "found_1", "found_2", "found_3up", "hint", "nothing_found", "kept", "kept_high", "kept_medium", "not_a_loft", "not_a_loft_high",
    "not_a_loft_medium", "undone", "refused_not_lined_up", "refused_no_floor", "refused_name", "refused_backup_failed", "refused_failed"))


def scan_correct_section(reports: list[dict]) -> list[str]:
    """The room scan correction's use and success, a scan's guessed boxes, the graphics-off line, a scan's outline
    from its walls (with scans of several rooms) and the lofts scans show, over the window:
    events and installs, the words not seen left out; and how many corrections were undone within a day."""
    keys = set(_SCAN_CORRECT_JS + _SCAN_CORRECT_SERVER + _SCAN_GUESS + _GFX_OFF + _SCAN_OUTLINE + _SCAN_LOFTS)
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    out: list[str] = []
    for title, rows in (("Room scan correction: the card and the line-up (once per check opened; events; installs)", _SCAN_CORRECT_JS),
                        ("Room scan correction: corrections made and undone, how far off the plans were (events; installs)", _SCAN_CORRECT_SERVER),
                        ("A room scan's furniture guessed as boxes: scans, boxes by kind, then boxes placed in the 3D house and "
                         "later changed or removed (events; installs)", _SCAN_GUESS),
                        ("Live Aboard's \"graphics switched off\" line (page loads; installs)", _GFX_OFF),
                        ("A room scan's outline from its walls (closed across open passages, or left open and why) and scans of several rooms (events; installs)", _SCAN_OUTLINE),
                        ("Lofts a room scan shows: Full Dataset ZIPs, lofts found, Keep and Not a loft (events; installs)", _SCAN_LOFTS)):
        out.append(title)
        out += [f"  {k.split(':', 1)[1]:<36} {use[k]:>7}  {len(who[k]):>4} installs" for k in rows if use[k]] or ["  none reported"]
    # Every correction an Undo can take back: the plan's (fit, points, overlay) and a scan placed on a measured map.
    made = sum(use[f"scan_correct:applied_{w}"] for w in ("fit", "points", "overlay")) + use["scan_correct:placed"]
    if made:
        back = use["scan_correct:undone_within_day"]
        out.append(f"  Corrections that didn't hold: {back} of {made} undone within a day ({100 * back // made}%)")
    # Each placed box is changed or removed at most once, never both (ws_house3d_import.scan_guess_saved), but the
    # window's changes and removals can be of boxes placed before it: set against the window's placed, at most 100 %.
    placed = use["scan_guess:placed"]
    if placed:
        back = use["scan_guess:changed"] + use["scan_guess:removed"]
        out.append(f"  Guessed boxes changed or removed while still as guessed: {back}, set against {placed} placed in the "
                   f"same window ({min(100, 100 * back // placed)}%; at most 100, as some may have been placed before it)")
    return out


# More of each RoomPlan file, stairs from a scan, a scan's history and a new scan's comparison, and the floor-stacking
# check (telemetry.SCAN_STOREY_EVENTS, SCAN_STAIRS_EVENTS, SCAN_HISTORY_EVENTS, FLOOR_STACK_EVENTS; 2026-12-21).
_SCAN_STOREY = tuple(f"scan_storey:{w}" for w in ("asked", "drawn", "picked", "linked", "others_matched", "curve_arc", "curve_chord",
                                                   "labels_named", "label_used"))
_SCAN_STAIRS = tuple(f"scan_stairs:{w}" for w in ("found", "kept", "not_stairs", "undone", "refused_not_lined_up", "refused_no_floor",
                                                   "refused_off", "refused_not_allowed", "refused_already", "refused_backup_failed",
                                                   "refused_failed"))
_SCAN_HISTORY = tuple(f"scan_history:{w}" for w in ("record", "rescan", "place_2", "place_3_5", "place_6up", "same_capture", "added_walls",
                                                     "added_tops", "added_openings", "added_stairs", "added_furniture", "added_floors",
                                                     "added_lofts", "compared", "lined_up", "not_lined_up", "changes_shown", "change_accepted",
                                                     "change_kept", "change_asked", "dropped", "restored", "taken", "kept_drawn", "undone",
                                                     "refused_no_outline", "refused_backup_failed", "refused_failed", "left_out_not_lined_up",
                                                     "left_out_apart", "turn_asked", "taken_turned", "refused_not_lined_up",
                                                     "refused_changed", "refused_old_page", "seen_by_2", "unsure", "replaced_auto",
                                                     "replaced_upload", "replaced_pressed", "replace_suggested", "replace_undone",
                                                     "replace_undo_refused", "replace_waits", "refused_nothing"))
_FLOOR_STACK = tuple(f"floor_stack:{w}" for w in ("seen_offset", "seen_lined_up", "seen_unsure", "seen_none", "moved", "moved_by_scan",
                                                   "moved_by_stairs", "moved_by_outline", "shift_lt20", "shift_20_50", "shift_gt50", "turned",
                                                   "moved_warned", "undone", "undo_refused", "refused_nothing", "refused_backup_failed",
                                                   "refused_failed", "refused_changed", "refused_old_page"))


def scan_history_section(reports: list[dict]) -> list[str]:
    """A scan's storeys, curves and labels, the stairs scans show, scan records and new scans compared, and the
    floor-stacking check, over the window: events and installs, the words not seen left out."""
    keys = set(_SCAN_STOREY + _SCAN_STAIRS + _SCAN_HISTORY + _FLOOR_STACK)
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    out: list[str] = []
    for title, rows in (("A room scan's storeys, curved walls and room labels (events; installs)", _SCAN_STOREY),
                        ("Stairs a room scan shows: found, kept in the 3D house or not (events; installs)", _SCAN_STAIRS),
                        ("Scan history: records kept, scans of one place fused into one model (details seen by 2+ captures and unsure ones counted), "
                         "what later scans added, changes answered, places re-placed over the rooms they cover and undone (events; installs)", _SCAN_HISTORY),
                        ("Floor stacking: what the check said (once per page), floors moved and undone (events; installs)", _FLOOR_STACK)):
        out.append(title)
        out += [f"  {k.split(':', 1)[1]:<36} {use[k]:>7}  {len(who[k]):>4} installs" for k in rows if use[k]] or ["  none reported"]
    return out


# Parked things outside show as Outside (telemetry.PARKED_OUTSIDE_EVENTS, 2026-12-21, only while
# positioning_parked_outside is on): each time a thing the owner chose went to the house's Outside area, or to no room
# in a house with none; beside it the installs with the switch on (features.parked_outside), and of them those with
# something chosen (env.parked_things: with nothing chosen the switch moves nothing).
_PARKED_OUTSIDE = ("parked_outside:area", "parked_outside:no_room")


# Alerts on Auto-detect waiting to be saved with their places (alert_recipients.WAIT_WORDS, env.alerts_waiting, from
# 0.38.375): each install's latest report, the houses still waiting and why. Words only, never a name.
_ALERTS_WAITING_WORDS = ("starting", "loading", "integration", "mailbox", "changing")
_ALERTS_WAITING_LABELS = {"starting": "Home Assistant still starting", "loading": "PadSpan's files still loading",
                          "integration": "an integration with notify targets not loaded",
                          "mailbox": "an SMTP notify entity unavailable", "changing": "the old pick keeps changing"}


def alerts_waiting_section(latest: dict[str, dict]) -> list[str]:
    """The houses whose alerts on Auto-detect are not saved yet (they still go by v0.38.374's rule), and why."""
    why = Counter(w for w in ((r.get("env") or {}).get("alerts_waiting") for r in latest.values()) if w in _ALERTS_WAITING_WORDS)
    out = [f"Alerts on Auto-detect not saved yet: {sum(why.values())} installs (still sent by the old rule)"]
    return out + ([f"  {_ALERTS_WAITING_LABELS[w]:<44} {why[w]:>5}" for w in _ALERTS_WAITING_WORDS if why[w]] or ["  none"])


# How the update saved the alerts on Auto-detect (alert_recipients.report_counts, env.alert_counts, from 0.38.375): each
# install's latest report, summed; and which way the alerts were sent over the window (telemetry.ALERT_SENT_EVENTS).
# Counts only, never an alert, a target or an address.
_ALERT_COUNTS = (("total", "Follow alerts"), ("update_placed", "saved by the update with a place"),
                 ("update_none", "saved by the update with no place (tell nobody)"),
                 ("update_unused", "  of those, with an address nothing could mail"),
                 ("owner", "places picked by the owner"), ("owner_none", "saved by the owner with no place"),
                 ("waiting", "still sent by the old rule"), ("unseen", "  of those, from before the update, not saved yet"),
                 ("chosen_before", "a target chosen outside this form (before the update, or in an older PadSpan since)"),
                 ("set_back", "set back to Auto-detect by an older PadSpan (tell nobody)"))
_ALERT_SENT = (("alert_sent:old_rule", "by the old rule"), ("alert_sent:places", "to their saved places"),
               ("alert_sent:nobody", "to nobody (no place)"))
# The owner's choices about where alarms go (telemetry.ALERT_PLACES_EVENTS, 2026-12-27), over the window.
_ALERT_PLACES = (("alert_places:backup_sent", "notices sent to the Settings places (the alerts failed to load)"),
                 ("alert_places:saved_now", "houses saved by Save now (not by settling)"),
                 ("alert_places:share_removed", "alerts whose share of the alarms was removed"))


def alert_counts_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """How the update's save went: its counts summed over the installs that report them (latest report each), the
    houses saved and not, and the alerts sent each way over the window. The kinds add up to the alerts (unseen and
    update_unused are parts of one); the sends are real alerts, never a Send Test."""
    rows = [c for c in ((r.get("env") or {}).get("alert_counts") for r in latest.values()) if isinstance(c, dict)]
    def _n(v):
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0
    saved = sum(1 for c in rows if c.get("house_saved") is True)
    out = [f"How the update saved the alerts: {len(rows)} installs report it, {saved} saved, {len(rows) - saved} not yet"]
    out += [f"  {label:<48} {sum(_n(c.get(k)) for c in rows):>6}  {sum(1 for c in rows if _n(c.get(k))):>4} installs"
            for k, label in _ALERT_COUNTS]
    sent: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in dict(_ALERT_SENT) or k in dict(_ALERT_PLACES):
                sent[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    out.append("  Follow alerts sent, real alerts only, not Tests (events; installs)")
    out += [f"    {label:<46} {sent[k]:>6}  {len(who[k]):>4} installs" for k, label in _ALERT_SENT]
    out.append("  Where alarms go, the owner's choices (events; installs)")
    return out + [f"    {label:<46} {sent[k]:>6}  {len(who[k]):>4} installs" for k, label in _ALERT_PLACES]


# Old phone tags (from the stable after 0.38.360): the tags replaced at the update, a usage count made once, at the
# start that replaced them (telemetry.PHONE_TAGS_EVENTS), over the window; the automations and scripts naming an old tag
# id now (env.phone_tag_waiting, ws_common.phone_keys_stats, in bands, only above 0), the latest report. Only installs
# on a version that says it are counted (it came with env.channel): an older report lacks both, which is not a 0.
_PHONE_TAG_BANDS = ("1_2", "3_5", "6_10", "gt10")
_PHONE_TAGS_REPLACED = "phone_tags:replaced"


def _by_channel(iids: set, latest: dict[str, dict]) -> str:
    return ", ".join(f"{ch} {sum(1 for i in iids if channel_of(latest[i]) == ch)}" for ch in _CHANNELS)


def phone_tags_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    able = {i for i, r in latest.items() if "channel" in (r.get("env") or {})}
    out = [f"Old phone tags: {len(able)} installs on a version that says it ({_by_channel(able, latest)})"]
    if not able:
        return out + ["  none can say it yet"]
    use, who = _use([r for r in reports if r.get("install_id") in able], (_PHONE_TAGS_REPLACED,))
    replaced = who[_PHONE_TAGS_REPLACED]
    out.append(f"  {'replaced at the update (tags; installs, over the window)':<58} {use[_PHONE_TAGS_REPLACED]:>5} tags  "
               f"{len(replaced):>4} installs ({_by_channel(replaced, latest)})")
    waiting = {i: (latest[i].get("env") or {}).get("phone_tag_waiting") for i in able}
    waiting = {i: b for i, b in waiting.items() if b in _PHONE_TAG_BANDS}
    c = Counter(waiting.values())
    out.append(f"  {'automations or scripts still naming one (latest report)':<58} {len(waiting):>4} installs "
               f"({_by_channel(set(waiting), latest)})"
               + ("; " + ", ".join(f"{b} {c[b]}" for b in _PHONE_TAG_BANDS if c[b]) if waiting else ""))
    return out


def parked_outside_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """Parked things outside: the installs with it on (latest report per install), and its moves over the window."""
    on = sum(1 for r in latest.values() if (r.get("features") or {}).get("parked_outside") is True)
    chose = sum(1 for r in latest.values() if (r.get("features") or {}).get("parked_outside") is True
                and (r.get("env") or {}).get("parked_things"))
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in _PARKED_OUTSIDE:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    out = [f"Parked things outside show as Outside: on in {on} installs, {chose} with things chosen; things moved "
           "(events; installs)"]
    return out + ([f"  {k.split(':', 1)[1]:<36} {use[k]:>7}  {len(who[k]):>4} installs" for k in _PARKED_OUTSIDE if use[k]]
                  or ["  none reported"])



# Held readings count in all of positioning (telemetry.HELD_READINGS_EVENTS, 2026-12-25, only while
# positioning_held_readings is on), of the house's own devices, a poll each: a held reading decided the floor, or the
# room (without it the answer would have been another); and how the hold of the receiver a device was loudest at
# ended: heard there again, the device heard elsewhere (a move seen), its time ran out (a move maybe shown late).
# Beside them the installs with the switch on (features.held_readings).
_HELD_READINGS = (("held_readings:floor", "a held reading decided the floor"),
                  ("held_readings:room", "a held reading decided the room"),
                  ("held_readings:back", "hold ended: heard there again"),
                  ("held_readings:elsewhere", "hold ended: heard elsewhere (a move seen)"),
                  ("held_readings:bound", "hold ended: its time ran out (maybe late)"))


def held_readings_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """Held readings count in all of positioning: the installs with it on (latest report per install), its counts."""
    on = sum(1 for r in latest.values() if (r.get("features") or {}).get("held_readings") is True)
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    words = dict(_HELD_READINGS)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in words and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    rows = [f"  {name:<44} {use[k]:>9}  {len(who[k]):>4} installs" for k, name in _HELD_READINGS if use[k]]
    return [f"Held readings count in all of positioning: on in {on} installs (events; installs)"] + (rows or ["  none reported"])

# Floor unsure where the signal map never measured (telemetry.LOCATION_EVENTS floor_unsure:*, 2026-12-22), each poll
# while the map has a map: the house's own devices with a spot, those of them shown "Floor unsure" so, and each time that
# came or went for one of them (how steady it is).
_FLOOR_UNSURE = (("floor_unsure:placed", "devices with a spot, a poll each"),
                 ("floor_unsure:unmeasured", "of them Floor unsure there, a poll each"),
                 ("floor_unsure:changed", "times it came or went"))


def floor_unsure_section(reports: list[dict]) -> list[str]:
    """Floor unsure where the map never measured, over the window: each count, its installs, and the share shown."""
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    words = dict(_FLOOR_UNSURE)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in words and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    rows = [f"  {name:<40} {use[k]:>9}  {len(who[k]):>4} installs" for k, name in _FLOOR_UNSURE if use[k]]
    if use["floor_unsure:placed"]:
        rows.append(f"  shown so: {100 * use['floor_unsure:unmeasured'] / use['floor_unsure:placed']:.2f} % of placed polls")
    return ["Floor unsure where the signal map never measured (events; installs)"] + (rows or ["  none reported"])


# The preset bars on the Atlas and in Mapping (telemetry.PRESET_BAR_EVENTS, 2026-12-24), each time: a Whole house Set that
# found no light or fan to remember, and a press the server or Home Assistant refused, by its button. Whether the empty
# Set's fix holds on real houses: set_empty should stay near none.
_PRESET_BAR = (("preset_bar:set_empty", "Set found nothing to remember"),
               ("preset_bar:refused:set", "Whole house Set refused"),
               ("preset_bar:refused:delete", "Whole house Delete refused"),
               ("preset_bar:refused:apply", "Whole house Apply refused"),
               ("preset_bar:refused:vacation", "Vacation Mode refused"),
               ("preset_bar:refused:look_apply", "look Apply refused"),
               ("preset_bar:refused:look_save", "look Save current refused"),
               ("preset_bar:refused:look_delete", "look Delete refused"))


def preset_bar_section(reports: list[dict]) -> list[str]:
    """The preset bars' empty Sets and refused presses over the window: each count and its installs."""
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    words = dict(_PRESET_BAR)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in words and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    rows = [f"  {name:<40} {use[k]:>9}  {len(who[k]):>4} installs" for k, name in _PRESET_BAR if use[k]]
    return ["Preset bars: empty Sets and refused presses (events; installs)"] + (rows or ["  none reported"])


# The drawn house's shape in positioning (telemetry.HOUSE_SHAPE_EVENTS, 2026-12-21): each choice switched on (features),
# what the house's own test said of it once a day, the rooms-right bands, the floor value's bands, and the stairs gate's
# decisions. Words and bands only.
_SHAPE_FEATURES = (("floor_loss", "Floor loss where a floor is"), ("room_heights", "Room raises and device heights"),
                   ("stairs_gate", "Stairs between floors"))
_SHAPE_JUDGED = ("better", "kept", "too_few", "rooms_down", "rooms_same", "rooms_up")
_SHAPE_EVENTS = (tuple(f"floor_loss:{w}" for w in (*_SHAPE_JUDGED, "db_lt4", "db_4_7", "db_7_10", "db_ge10"))
                 + tuple(f"heights:{w}" for w in _SHAPE_JUDGED)
                 + tuple(f"stairs:{w}" for w in ("better", "kept", "too_few", "robovac_down", "robovac_same", "robovac_up")))
_SHAPE_DECISIONS = ("stairs:held", "stairs:at_stairs", "stairs:lasting")


def house_shape_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """The drawn house's shape in positioning: installs with each choice on, then the test's answers (days; installs)
    and the stairs gate's decisions (events; installs), the words not seen left out."""
    out = ["The drawn house's shape in positioning: installs with each choice on"]
    for key, name in _SHAPE_FEATURES:
        n = sum(1 for r in latest.values() if ((r.get("features") or {}).get(key) is True))
        out.append(f"  {name:<36} {n:>4} installs")
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    keys = set(_SHAPE_EVENTS + _SHAPE_DECISIONS)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    for title, rows in (("  What each house's own test said (days; installs)", _SHAPE_EVENTS),
                        ("  The stairs gate's floor changes (events; installs)", _SHAPE_DECISIONS)):
        out.append(title)
        out += [f"    {k:<34} {use[k]:>7}  {len(who[k]):>4} installs" for k in rows if use[k]] or ["    none reported"]
    return out


# The rooms you can walk between (room_graph.py, 2026-12-21; positioning_room_connections, off by default). From each
# install's latest report, env.room_connections (room_graph.report): the installs with links stored, per kind how many
# have some and how many in bands, derived against the owner's (and those edited or turned off), and, only from installs
# with the setting on, the house's own test (clearly better, not, too few spots) with the rooms right before and after in
# bands. Then the events over the window (telemetry.ROOM_CONNECTIONS_EVENTS): the test's answers, once a day each; moves
# held back; the owner's changes. Held equal to telemetry.py by tests/test_telemetry_room_connections.py.
_RC_KINDS = ("door", "opening", "passage", "loft", "stairs", "exterior", "divider")
_RC_SOURCES = ("derived", "owner", "edited", "off")
_RC_COUNT_BANDS = ("0", "1_2", "3_5", "6_10", "gt10")
_RC_ROOM_BANDS = ("lt50", "50_70", "70_85", "85_95", "ge95")
_RC_TESTS = ("better", "kept", "too_few")
_ROOM_CONNECTIONS = tuple(f"room_connections:{w}" for w in _RC_TESTS + ("held_far", "held_see", "add", "add_divider", "set", "remove", "reset"))


def room_connections_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    told = {iid: (r.get("env") or {}).get("room_connections") for iid, r in latest.items()}
    told = {iid: p for iid, p in told.items() if isinstance(p, dict) and p}
    out = ["Room connections: the rooms you can walk between (env.room_connections, latest report per install; installs)",
           f"  installs with links: {len(told)} of {len(latest)}"]
    some = _RC_COUNT_BANDS[1:]
    for title, keys in (("  by kind: installs with some, and how many links (bands)", _RC_KINDS),
                        ("  derived, the owner's, edited, turned off: installs with some, and how many links (bands)", _RC_SOURCES)):
        rows = []
        for k in keys:
            c = Counter(p[k] for p in told.values() if p.get(k) in some)
            if c:
                rows.append(f"    {k:<10}{sum(c.values()):>5} installs   " + ", ".join(f"{b} {c[b]}" for b in some if c[b]))
        if rows:
            out += [title, *rows]
    tested = [p for p in told.values() if p.get("test") in _RC_TESTS]
    out.append(f"  the house's own test (setting on): {len(tested)} installs"
               + "".join(f", {w} {sum(1 for p in tested if p['test'] == w)}" for w in _RC_TESTS))
    pairs = Counter((p["test"], p["before"], p["after"]) for p in tested
                    if p.get("before") in _RC_ROOM_BANDS and p.get("after") in _RC_ROOM_BANDS)
    for (w, b, a), c in sorted(pairs.items(), key=lambda kv: (_RC_TESTS.index(kv[0][0]), _RC_ROOM_BANDS.index(kv[0][1]),
                                                              _RC_ROOM_BANDS.index(kv[0][2]))):
        out.append(f"    {w:<8} rooms right {b} -> {a}: {c} installs")
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in _ROOM_CONNECTIONS and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    out.append("  the test's answers (once a day each), moves held back, the owner's changes (events; installs)")
    out += [f"    {k.split(':', 1)[1]:<14} {use[k]:>7}  {len(who[k]):>4} installs" for k in _ROOM_CONNECTIONS if use[k]] or ["    none reported"]
    return out


# Calibration → Radio verifier (telemetry.RADIO_VERIFY_EVENTS, 2026-12-21): each check's verdict and what was done there.
_RADIO_VERIFY = tuple(f"radio_verify:{k}" for k in ("verified", "double", "louder", "few", "deaf", "unheard", "too_close", "wrong_radio_swapped",
                                                   "wrong_radio_misplaced", "wrong_radio_unplaced", "disabled", "reenabled", "nudged",
                                                   "moved", "check_removed", "swapped", "moved_here", "placed_here", "taken_off",
                                                   "undone"))


def _events_section(title: str, reports: list[dict], keys: tuple[str, ...], width: int) -> list[str]:
    """Usage counts over the window: each word, events and installs, the words not seen left out."""
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    return [title] + ([f"  {k.split(':', 1)[1]:<{width}} {use[k]:>7}  {len(who[k]):>4} installs" for k in keys if use[k]]
                      or ["  none reported"])


def radio_verify_section(reports: list[dict]) -> list[str]:
    """The Radio verifier over the window: each verdict and action, events and installs, the words not seen left out."""
    return _events_section("Radio verifier: verdicts and what was done (events; installs)", reports, _RADIO_VERIFY, 36)


# Live Aboard's "Where your house is" (telemetry.HOUSE3D_COMPASS_EVENTS, 2026-12-22): the card a hold on the compass
# opens, north saved from it, the coordinates copied, its links followed.
_COMPASS_CARD = tuple(f"house3d_compass:{w}" for w in ("opened", "north_saved", "copied", "go_ha", "go_bridge"))


def compass_card_section(reports: list[dict]) -> list[str]:
    """Where your house is over the window: each word, events and installs, the words not seen left out."""
    return _events_section("Where your house is (a hold on Live Aboard's compass): opened and used (events; installs)",
                           reports, _COMPASS_CARD, 14)


# Live Aboard's bottom bar and its "How it works" card (telemetry.HOUSE3D_BAR_EVENTS, 2026-12-24): each bar button pressed,
# one word each; the card opened from Views ▾ or the ⋯ list, on a wall, a touch screen or with a mouse.
_BAR_BUTTONS = tuple(f"house3d_bar:{w}" for w in ("cut", "up", "down", "glass", "roof", "floor_up", "floor", "floor_down", "all",
                                                  "explode", "walk", "iso", "top", "turn", "fit", "views", "walls_menu", "view_menu",
                                                  "full", "plan_3d", "plan"))
_HOW_IT_WORKS = tuple(f"house3d_help:{f}:{k}" for f in ("views", "show", "homes") for k in ("wall", "touch", "mouse"))


def la3d_bar_section(reports: list[dict]) -> list[str]:
    """Live Aboard's bar and How it works over the window: each word, events and installs, the words not seen left out."""
    return (_events_section("Live Aboard's bottom bar: each button pressed (events; installs)", reports, _BAR_BUTTONS, 10)
            + _events_section("Live Aboard's How it works opened, from:screen (events; installs)",
                              reports, _HOW_IT_WORKS, 12))


# Live Aboard's names of what is tracked (telemetry.HOUSE3D_NAME_EVENTS, 2026-12-24), once per page load each: names laid
# out, a chip for dots on each other, one opened by a tap, and a layout that could not keep every name apart.
_NAME_LAYOUT = tuple(f"house3d_names:{w}" for w in ("laid", "grouped", "opened", "crowded"))


def name_layout_section(reports: list[dict]) -> list[str]:
    """Live Aboard's names over the window: page loads with names laid out, a chip, one opened, and names it could not
    keep apart (crowded), each with its installs; the words not seen left out."""
    return _events_section("Live Aboard's names of tags and people: laid out, chips, opened, crowded (page loads; installs)",
                           reports, _NAME_LAYOUT, 10)


# The Overview's faults fixed (telemetry.OVERVIEW_UI_EVENTS, 2026-12-24): the phone's alarm pill opened (each tap), and
# once per page load each the Flat map zoomed by wheel, pinch, keys or a button, a Flat-map device placed by its real
# position or by its room.
_OVERVIEW_UI = tuple(f"overview_ui:{w}" for w in ("alarm_pill", "flat_zoom_wheel", "flat_zoom_pinch", "flat_zoom_keys",
                                                  "flat_zoom_button", "flat_place_position", "flat_place_room"))


def overview_ui_section(reports: list[dict]) -> list[str]:
    """The Overview's fixed faults over the window: each word, events and installs, the words not seen left out."""
    return _events_section("Overview: phone alarm pill opened; Flat map zoomed (page loads) and its devices placed by "
                           "position or room (page loads) (events; installs)", reports, _OVERVIEW_UI, 20)


# Small rooms read as the robovac cleans (telemetry.ROBOT_DWELL_EVENTS, robot.beacon.small_rooms, 2026-12-22): a small
# room's whole visit recorded as one reading, and a visit given up as too short for one.
_SMALL_ROOMS = ("robot_dwell:room_read", "robot_dwell:room_short")


def small_rooms_section(reports: list[dict]) -> list[str]:
    """Small rooms read as the robovac cleans over the window: readings made and visits too short, events and installs."""
    return _events_section("Small rooms read as the robovac cleans (events; installs)", reports, _SMALL_ROOMS, 14)


# A robovac clean's backups that could not be made (telemetry.ROBOT_DWELL_EVENTS): points_not_backed_up a clean's points
# left out because the backup before its first point failed; take_back_not_backed_up (2026-12-24) points PadSpan took
# back out as not good though no backup of them could be made first. Both should stay at nothing: a count here is a
# house whose storage could not be written.
_CLEAN_NO_BACKUP = ("robot_dwell:points_not_backed_up", "robot_dwell:take_back_not_backed_up")


def clean_no_backup_section(reports: list[dict]) -> list[str]:
    """A robovac clean's backups that could not be made, over the window: each word, events and installs."""
    return _events_section("Robovac clean: a backup that could not be made (events; installs)", reports,
                           _CLEAN_NO_BACKUP, 26)


# Ripple's radio links on the Atlas (ripple.report, env.ripple links_*, 2026-12-22; atlas_ripple_enabled, the feature
# ripple_links): pairs of switches, and how many the Atlas draws, only near, or not at all and why. Held equal to
# ripple.LINK_KEYS by tests/test_telemetry.py.
_RIPPLE_LINKS = ("pairs", "drawn", "near", "unplaced", "floors", "together")


# The Atlas page's rail and type filter (telemetry.py ATLAS_RAIL_EVENTS, UI review 2026-12-24; held equal by
# tests/test_atlas_readable.py), each with the words of its line here.
_ATLAS_RAIL = (("atlas_rail:layers", "☰ Filter drawer opened"), ("atlas_rail:presets", "★ Presets drawer opened"),
               ("atlas_rail:view", "⚙ View drawer opened"), ("atlas_filter:clear", "\"Showing: … only\" ✕ pressed"),
               ("atlas_filter:dimmed_tap", "a tap on a dimmed device"), ("atlas_zoom:wheel", "ctrl/⌘ wheel or pinch zoom (page loads)"))
# The Atlas regrouped (telemetry.py ATLAS_HOMES_EVENTS; held equal by tests/test_atlas_homes.py): the layout a page drew,
# a home opened, a Layers set picked.
_ATLAS_HOMES = (("atlas_layout:classic", "page loads on the classic layout"), ("atlas_layout:rail", "page loads on the rail layout"),
               ("atlas_layout:homes", "page loads regrouped (five homes)"), ("atlas_home:layers", "Layers opened"),
               ("atlas_home:scenes", "Scenes opened"), ("atlas_home:announce", "Announce pressed (regrouped)"),
               ("atlas_home:screen", "This screen opened"), ("atlas_set:everyday", "set Everyday picked"), ("atlas_set:lights", "set Lights picked"),
               ("atlas_set:comfort", "set Comfort picked"), ("atlas_set:security", "set Security picked"),
               ("atlas_set:cleaning", "set For cleaning picked"), ("atlas_set:everything", "set Everything picked"),
               ("atlas_homes_fallback:load", "regrouped file missed, rail shown"), ("atlas_homes_retry:load:ok", "regrouped file, retry worked"),
               ("atlas_homes_retry:load:fail", "regrouped file, retry failed"), ("atlas_set:own", "My own picked (own lines back)"))


def atlas_rail_section(reports: list[dict]) -> list[str]:
    """The Atlas page's rail over the window: which drawer people open, the "Showing: … only" sign's ✕, taps on devices
    the type filter dims and the mouse wheel's zoom; events and installs, the words not seen left out."""
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    keys = {k for k, _ in _ATLAS_RAIL}
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    return ["Atlas rail, type filter and wheel zoom (events; installs)"] + (
        [f"  {w:<34} {use[k]:>7}  {len(who[k]):>4} installs" for k, w in _ATLAS_RAIL if use[k]] or ["  none reported"])


def atlas_homes_section(reports: list[dict]) -> list[str]:
    """The Atlas regrouped over the window: the layout pages drew, which home people open, which Layers set they pick;
    events and installs, the words not seen left out."""
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    keys = {k for k, _ in _ATLAS_HOMES}
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys:
                use[k] += int(v or 0)
                who[k].add(r.get("install_id"))
    return ["Atlas layout, homes and Layers sets (events; installs)"] + (
        [f"  {w:<34} {use[k]:>7}  {len(who[k]):>4} installs" for k, w in _ATLAS_HOMES if use[k]] or ["  none reported"])


# Every Atlas control by what a press changes (telemetry.py ATLAS_CONTROLS, 2026-12-25; held equal by
# tests/test_telemetry.py): atlas_ctl:<layout>:<control>, the same control word in every layout, so the three layouts can
# be set side by side; the page loads of each (atlas_layout:<layout>) beside them.
_ATLAS_LAYOUTS = ("classic", "rail", "homes")
_ATLAS_CONTROLS = (
    ("floor", "floor_all", "flat", "3d", "zoom_in", "zoom_out", "zoom_fit")
    + tuple(f"walls:{w}" for w in ("cut", "up", "down", "glass", "roof")) + ("camera:tilted", "camera:top", "turn")
    + tuple(f"goto:{w}" for w in ("whole_house", "find_active", "room", "saved_view", "save_view", "home_view", "set_home")) + ("walk",)
    + tuple(f"set:{w}" for w in ("everyday", "lights", "comfort", "security", "cleaning", "everything", "own"))
    + tuple(f"kind:{k}" for k in ("all", "light", "strip", "fan", "motion", "temp", "humidity", "air", "lock", "door", "flood", "wifi"))
    + tuple(f"line:{k}" for k in (
        "lights", "glow", "strips", "fans", "scenes", "light_taps", "light_buttons", "emergency_button", "room_switch", "motion_sensors",
        "motion_rooms", "motion_reach", "ripple_links", "readouts", "room_climate", "doors", "windows", "covers", "locks", "room_shades",
        "railings", "radios", "tags", "people", "trails", "codes", "furniture", "devices", "scan_furniture", "stairs", "room_names",
        "room_outlines", "room_row", "floor_outlines", "other_floors", "edgecut", "puzzle", "energy", "room_controls", "robot_vacuum",
        "robot_button", "glass_walls", "roof", "rain", "theme", "forest", "visitors", "explode")) + ("heatmap",)
    + ("scene_apply", "scene_off", "scene_save", "scene_delete", "vacation", "announce_open", "announce_send")
    + tuple(f"screen:{w}" for w in ("full", "hide", "howto", "where", "look", "save_view", "reset_view"))
    + tuple(f"card:{w}" for w in ("light", "lock", "sensor", "room", "floor", "person", "tag", "robovac"))
    + tuple(f"menu:{w}" for w in ("filter", "presets", "view", "show", "layers", "scenes", "screen", "views", "walls", "view_3d", "goto"))
    + ("defaults",)
)


# The first version whose reports can carry the presses (0.38.375 and older count the layout's page loads only).
_ATLAS_CTL_FROM = (0, 38, 376)


def _carries_presses(r: dict) -> bool:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(r.get("version") or ""))
    return bool(m) and tuple(int(x) for x in m.groups()) >= _ATLAS_CTL_FROM


def atlas_controls_section(reports: list[dict], exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Every Atlas control over the window, one row per control by what it changes, one column per layout: presses and
    the installs that pressed it there; the page loads of each layout first, only from versions that can carry the
    presses (_ATLAS_CTL_FROM), so a layout's presses per load are not read against loads that could send none. Then
    the controls of the fixed list no install pressed in any layout, with how many installs reported any (said only once
    some install has). `exclude`: installs left out (--exclude-install-id: the owner's own house)."""
    use: Counter = Counter()
    who: dict[tuple[str, str], set] = defaultdict(set)
    loads: Counter = Counter()
    load_who: dict[str, set] = defaultdict(set)
    known = set(_ATLAS_CONTROLS)
    for r in reports:
        if r.get("install_id") in exclude or not _carries_presses(r):
            continue
        for k, v in (r.get("usage") or {}).items():
            parts = str(k).split(":", 2)
            n = int(_num(v) or 0)
            if n <= 0:
                continue
            if parts[0] == "atlas_layout" and len(parts) == 2 and parts[1] in _ATLAS_LAYOUTS:
                loads[parts[1]] += n
                load_who[parts[1]].add(r.get("install_id"))
            elif parts[0] == "atlas_ctl" and len(parts) == 3 and parts[1] in _ATLAS_LAYOUTS and parts[2] in known:
                use[(parts[2], parts[1])] += n
                who[(parts[2], parts[1])].add(r.get("install_id"))
    head = ["Atlas controls, by what they change (presses; installs), per layout",
            f"  {'control':<24}" + "".join(f"{lay:>14}" for lay in _ATLAS_LAYOUTS)]
    def cell(n: int, i: int) -> str:
        return f"{n}; {i}" if n else "-"
    rows = [f"  {'(page loads)':<24}" + "".join(f"{cell(loads[lay], len(load_who[lay])):>14}" for lay in _ATLAS_LAYOUTS)]
    pressed = [c for c in _ATLAS_CONTROLS if any(use[(c, lay)] for lay in _ATLAS_LAYOUTS)]
    rows += [f"  {c:<24}" + "".join(f"{cell(use[(c, lay)], len(who[(c, lay)])):>14}" for lay in _ATLAS_LAYOUTS) for c in pressed]
    if not pressed:
        return head + rows + ["  none reported"]
    rows.append("  (-: no press; a control a layout does not offer, such as menu:filter outside the rail, stays -)")
    never = [c for c in _ATLAS_CONTROLS if c not in pressed]
    reporting = len(set().union(*who.values()))
    out = head + rows + ["", f"Atlas controls never pressed in any install ({len(never)} of {len(_ATLAS_CONTROLS)}; "
                             f"{reporting} install(s) reported any)"]
    line = " "
    for c in never:
        if len(line) + len(c) + 1 > 110:
            out.append(line)
            line = " "
        line += " " + c
    if never:
        out.append(line)
    else:
        out.append("  none: every control was pressed somewhere")
    return out


def ripple_links_section(latest: dict[str, dict]) -> list[str]:
    """Ripple's links, latest report per install: the installs with Ripple, those reading it, the line ticked, and
    each link count summed over the installs that read it."""
    told = [(r.get("env") or {}).get("ripple") for r in latest.values()]
    read = [t for t in told if isinstance(t, dict) and "links_pairs" in t]
    ticked = sum(1 for r in latest.values() if (r.get("features") or {}).get("ripple_links") is True)
    out = [f"Ripple's radio links: {sum(isinstance(t, dict) for t in told)} installs with Ripple, {len(read)} reading "
           f"it, the line ticked in {ticked} (links, summed; latest report per install)"]
    return out + ([f"  {k:<10} {sum(int(_num(t.get('links_' + k)) or 0) for t in read):>7}" for k in _RIPPLE_LINKS]
                  if read else ["  none reported"])


def _mapping(r: dict) -> dict:
    m = (r.get("env") or {}).get("mapping")
    return m if isinstance(m, dict) else {}


def mapping_section(rows: dict[tuple[str, str], dict], reports: list[dict]) -> list[str]:
    """Where houses with a plan are stuck, per day; the latest report's rule
    word, plan age and Claude; the Plans tool's walls over the window."""
    days: dict[str, Counter] = defaultdict(Counter)
    for (_iid, d), r in rows.items():
        st = _mapping(r).get("stuck")
        if isinstance(st, str):
            days[d][st] += 1
    if not days:
        return ["Getting to a map: no install has sent env.mapping yet"]
    out = ["Getting to a map: installs with a plan, stuck at (per day)",
           "  day         " + "  ".join(f"{w:>24}" for w in _STUCK_WORDS)]
    for d in sorted(days):
        out.append(f"  {d}  " + "  ".join(f"{days[d][w]:>24}" for w in _STUCK_WORDS))
    latest: dict[str, dict] = {}
    for (iid, _d), r in sorted(rows.items(), key=lambda kv: kv[0][1]):
        latest[iid] = r
    stuck = [r for r in latest.values() if _mapping(r)]
    for title, key in (("the helper's rule says", lambda r: _mapping(r).get("wizard")),
                       ("plan age", lambda r: _mapping(r).get("plan_age")),
                       ("helper state", lambda r: _mapping(r).get("wizard_state")),
                       ("Claude (env.ai.claude)", lambda r: ((r.get("env") or {}).get("ai") or {}).get("claude")),
                       ("a usable Claude not chosen", lambda r: ((r.get("env") or {}).get("ai") or {}).get("claude_available"))):
        c = Counter(str(key(r)) for r in stuck if isinstance(key(r), str))
        out.append(f"  {title}: " + (", ".join(f"{k} {v}" for k, v in c.most_common()) or "-"))
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if (k in _MAPPING_FUNNEL or k in _WIZARD_FUNNEL or k in _RECEIVERS_ROOMS or k in _SCALE_NUDGE or k in _SETUP_NEXT
                    or k in _PLAN_UPLOAD or k in _STARTER_HOUSE or k in dict(_CALIB_FLOOR)):
                use[k] += v
                who[k].add(r.get("install_id"))
    out.append("  The Plans tool (events over the window; installs)")
    for k in _MAPPING_FUNNEL:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Let Claude draw your rooms, the helper's funnel (events over the window; installs; words not seen left out)")
    for k in _WIZARD_FUNNEL:
        if use[k]:
            out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Put my receivers in their rooms (events over the window; installs; words not seen left out)")
    for k in _RECEIVERS_ROOMS:
        if use[k]:
            out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Mapping → Upload: a picture picked, and what came of Upload; drawing rooms in the Setup Wizard; the ways to a plan "
               "(rough_plan: seen is the base; the walk-through's screens; why a scan was refused; what a read scan held) (events over the window; installs)")
    for k in _PLAN_UPLOAD:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Start with a rough house from your Home Assistant rooms (offered is the base; made is the server's count) (events over the window; installs)")
    for k in _STARTER_HOUSE:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Set this plan's scale now, after an upload (events over the window; installs)")
    for k in _SCALE_NUDGE:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Next: from one setup step to the next (events over the window; installs)")
    for k in _SETUP_NEXT:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs")
    out.append("  Calibration: a floor no point could go on (events over the window; installs)")
    for k, what in _CALIB_FLOOR:
        out.append(f"    {k:<36} {use[k]:>7}  {len(who[k]):>4} installs  {what}")
    return out


# Getting a map, and buying (2026-11-16, owner: "no maps means not purchasing"): env.plans of each install's latest
# report (telemetry.plan_sources: where its plans came from, and how far the furthest of each kind has got), set
# against its tier. An install that sends no env.plans has no plan, or runs a version from before it was sent.
_PLAN_SOURCES = ("picture", "sketch", "blank", "scan")
_PLAN_STAGES = ("unscaled", "scaled", "receivers", "rooms", "full")


def plans_section(latest: dict[str, dict]) -> list[str]:
    out = ["Getting a map, and buying (latest report per install; installs)"]
    told = {iid: (r.get("env") or {}).get("plans") for iid, r in latest.items()}
    told = {iid: p for iid, p in told.items() if isinstance(p, dict) and p}
    out.append(f"  installs saying where their plans came from: {len(told)} of {len(latest)}")
    if not told:
        return out

    def furthest(p: dict) -> str:
        return _PLAN_STAGES[max((_PLAN_STAGES.index(p[s]) for s in _PLAN_SOURCES if p.get(s) in _PLAN_STAGES), default=0)]

    out.append("  by where the plan came from: installs with one, and how far its furthest has got")
    out.append(f"    {'source':<10}{'installs':>9}  " + "".join(f"{s:>11}" for s in _PLAN_STAGES))
    for src in _PLAN_SOURCES:
        c = Counter(p[src] for p in told.values() if p.get(src) in _PLAN_STAGES)
        if c:
            out.append(f"    {src:<10}{sum(c.values()):>9}  " + "".join(f"{c[s]:>11}" for s in _PLAN_STAGES))
    # The room scans counted apart (telemetry.PLAN_SCAN_COUNTS, 2026-12-27): files (scan_n), scanning sessions and places;
    # 2026-12-28, the groups of scans that won't line up with their place and the places of one scan off the plan.
    rows_ = (("scan_n", "files"), ("scan_captures_n", "captures"), ("scan_places_n", "places"), ("scan_not_lined_up_n", "not lined up"),
             ("scan_off_plan_n", "off the plan"))
    scans = {k: Counter(p[k] for p in told.values() if p.get(k)) for k, _w in rows_}
    if any(scans.values()):
        out.append("  room scans counted apart: installs by how many (files, the captures they come from, the places they make, "
                   "scans that won't line up with their place, places of one scan off the plan)")
        out.append(f"    {'':<16}" + "".join(f"{b:>8}" for b in ("1", "2_3", "4_plus")))
        for k, word in rows_:
            out.append(f"    {word:<16}" + "".join(f"{scans[k][b]:>8}" for b in ("1", "2_3", "4_plus")))
    out.append("  tier by how far the house's furthest plan has got (no plan told: its own row)")
    tiers = sorted({str(r.get("tier") or "?") for r in latest.values()})
    out.append(f"    {'furthest plan':<14}" + "".join(f"{t:>12}" for t in tiers))
    rows = Counter((furthest(told[iid]) if iid in told else "none told", str(r.get("tier") or "?")) for iid, r in latest.items())
    for st in ("none told", *_PLAN_STAGES):
        if any(rows[(st, t)] for t in tiers):
            out.append(f"    {st:<14}" + "".join(f"{rows[(st, t)]:>12}" for t in tiers))
    return out


# Power teams (env.power_teams, 2026-11-21; telemetry.power_teams_report): smart bulbs fed by a wall dimmer or switch,
# run as one light. From each install's latest report: the installs with a team and how their teams are set up, and,
# team or not, the house's colour bulbs by brand and integration, which is who could use a team. Then the team card's
# buttons over the window (telemetry.TEAM_CARD_EVENTS, held equal by tests/test_telemetry_power_teams.py).
_TEAM_CARD = tuple(f"team_card:{w}" for w in ("opened", "power_cut", "power_on", "day", "sleep", "retry",
                                              "wake_saved", "curve_saved", "off_mode_saved", "sleep_now", "wake_skip",
                                              "bedtime_saved", "night_saved")) + ("team_tap",)
# Someone else's off a team let stand where it would once have undone it (telemetry.TEAM_SWITCH_EVENTS).
_TEAM_SWITCH = tuple(f"team_switch:{w}" for w in ("off_kept", "bulb_left_off"))
_TEAM_COUNTS = (("with_power", "with a wall control"), ("adaptive", "follow the day"), ("curve_changed", "own curve"),
                ("sun_shifted", "sun times moved"), ("wake_on", "wake-up on"), ("wake_weekend", "weekend wake time"),
                ("wake_day_times", "own wake time on a weekday"),
                ("bedtime_on", "bedtime on"), ("night_on", "night light on"), ("resume_set", "hand-back timed"),
                ("keep_colour", "keep a hand's colour for the day"), ("colour_brightness", "dim their colour-only lights with the day"),
                ("colour_only", "colour-only lights in them"), ("colour_only_power", "of those, on their own plug"))
_TEAM_WORDS = (("power_domain", "wall control is a"), ("power_platform", "wall control run by"), ("off", "turned off by"),
               ("team_size", "bulbs per team"), ("wake_fade", "wake-up fade (minutes)"), ("bulb_brand", "team bulbs by brand"),
               ("bulb_platform", "team bulbs run by"), ("colour_bulbs_by_brand", "every colour bulb by brand"),
               ("colour_bulbs_by_platform", "every colour bulb run by"))


def power_teams_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    told = {iid: (r.get("env") or {}).get("power_teams") for iid, r in latest.items()}
    told = {iid: p for iid, p in told.items() if isinstance(p, dict) and p}
    teams = {iid: p for iid, p in told.items() if (_num(p.get("n")) or 0) > 0}
    out = ["Power teams and colour bulbs (env.power_teams, latest report per install)",
           f"  installs with a team: {len(teams)} of {len(latest)}; teams {sum(int(_num(p.get('n')) or 0) for p in teams.values())},"
           f" bulbs in them {sum(int(_num(p.get('bulbs')) or 0) for p in teams.values())}"]
    if teams:
        out.append("  teams that " + ", ".join(
            f"{label} {sum(int(_num(p.get(k)) or 0) for p in teams.values())}" for k, label in _TEAM_COUNTS))
    out.append(f"  installs with any colour bulb: {sum(1 for p in told.values() if isinstance(p.get('colour_bulbs_by_brand'), dict))}"
               f" (with a Hue bulb: {sum(1 for p in told.values() if _num((p.get('colour_bulbs_by_brand') or {}).get('hue')))})")
    for key, title in _TEAM_WORDS:
        n: Counter = Counter()
        who: Counter = Counter()
        for p in told.values():
            words = p.get(key)
            for w, c in (words.items() if isinstance(words, dict) else ()):
                if _num(c):
                    n[str(w)] += int(_num(c))
                    who[str(w)] += 1
        if n:
            out.append(f"  {title}: " + ", ".join(f"{w} {c} ({who[w]} installs)" for w, c in n.most_common()))
    use: Counter = Counter()
    users: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if (k in _TEAM_CARD or k in _TEAM_SWITCH) and _num(v):
                use[k] += int(_num(v))
                users[k].add(r.get("install_id"))
    out.append("  The team card and taps on the map (events over the window; installs)")
    for k in _TEAM_CARD:
        out.append(f"    {k:<36} {use[k]:>7}  {len(users[k]):>4} installs")
    out.append("  Someone else's off a team let stand (events over the window; installs)")
    for k in _TEAM_SWITCH:
        out.append(f"    {k:<36} {use[k]:>7}  {len(users[k]):>4} installs")
    return out


# Rooms and walls for the radio (2026-12-21, each switch off by default): the switches (features.innermost_room,
# outdoor_rooms, wall_materials, latest report per install), their days and verdicts (usage room_rules:* and wall_fix:*,
# telemetry.ROOM_RULES_EVENTS and WALL_FIX_EVENTS, summed over the window), and what the houses have (env.wall_classes,
# env.nested_rooms, env.outdoor_rooms). Counts and bands only.
_ROOM_RULE_SWITCHES = (("innermost_room", "a room drawn inside another wins"), ("outdoor_rooms", "decks and patios count as outdoors"),
                       ("wall_materials", "learns what each kind of wall costs"))


def room_rules_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """The three choices: on in how many installs, what they did over the window, and the houses' walls and rooms."""
    out = ["Rooms and walls for the radio (switches: latest report per install; days and verdicts: events over the window; installs)"]
    for key, words in _ROOM_RULE_SWITCHES:
        on = sum(1 for r in latest.values() if (r.get("features") or {}).get(key) is True)
        out.append(f"  {words}: on in {on} installs")
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if (k.startswith("room_rules:") or k.startswith("wall_fix:")) and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    out += [f"    {k:<40} {use[k]:>7}  {len(who[k]):>4} installs" for k in sorted(use)] or ["    no days or verdicts reported"]
    for field, title in (("wall_classes", "walls by kind"), ("outdoor_rooms", "outdoor rooms on the house's floors")):
        n: Counter = Counter()
        homes: Counter = Counter()
        for r in latest.values():
            for w, c in _dicts((r.get("env") or {}).get(field)):
                if _num(c):
                    n[str(w)] += int(_num(c))
                    homes[str(w)] += 1
        out.append(f"  {title}: " + (", ".join(f"{w} {c} ({homes[w]} installs)" for w, c in n.most_common()) or "none reported"))
    nested = [int(_num((r.get("env") or {}).get("nested_rooms")) or 0) for r in latest.values()]
    out.append(f"  rooms drawn inside another room: {sum(nested)} in {sum(1 for x in nested if x)} installs")
    return out


# Doors and windows linked to a sensor (2026-12-21: each kind opens, a sensor that reads backwards is read the right way
# round, a cover opens): what the houses have (env.linked_walls by class, env.inverted_walls, latest report per install)
# and the days each change made a difference (usage linked_doors:*, telemetry.LINKED_DOOR_EVENTS, windows apart from
# doors, summed over the window). Counts only.
def linked_doors_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """Linked doors and windows: how many, by class, how many read backwards, and the days a reading mattered."""
    out = ["Doors and windows linked to a sensor (what the houses have: latest report per install; days: events over the window)"]
    n: Counter = Counter()
    homes: Counter = Counter()
    for r in latest.values():
        for w, c in _dicts((r.get("env") or {}).get("linked_walls")):
            if _num(c):
                n[str(w)] += int(_num(c))
                homes[str(w)] += 1
    out.append("  linked, by kind: " + (", ".join(f"{w} {c} ({homes[w]} installs)" for w, c in n.most_common()) or "none reported"))
    inv = [int(_num((r.get("env") or {}).get("inverted_walls")) or 0) for r in latest.values()]
    out.append(f"  sensor reads backwards: {sum(inv)} in {sum(1 for x in inv if x)} installs")
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k.startswith("linked_doors:") and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    out += [f"    {k:<40} {use[k]:>7}  {len(who[k]):>4} installs" for k in sorted(use)] or ["    no days reported"]
    return out


# Add-ons (the owner's, 2026-11-25). The report's top-level `addons` (custom_components/padspan_ha/addon_report.py: the
# licence as one word, the add-ons a key carries and their time left, the features that moved from free into one, the
# ones used, what the house has that an add-on is for) and the funnel in `usage` (telemetry.ADDON_EVENTS: offers by
# place, the site opened, keys entered, add-ons gained and when against the sale, the sale card). Licence, holdings,
# market and the moved cohort are each install's latest report; the funnel is summed over every report; use and licence
# changes read each install's reports over the window. tests/test_addon_dashboards.py holds these lists to the sender's.
_ADDONS = ("audio", "alarm", "wifi", "climate", "timetravel", "vacation", "looks", "forensics", "insights", "maps", "lighting",
           "vacuum", "energy", "c4local")
# Not sold before these moments (licence.ADDON_ON_SALE_FROM): everyone's until then, so "on it" is every install.
_ADDON_ON_SALE_FROM = {"maps": "2026-12-01T08:00:00Z", "vacuum": "2026-12-01T08:00:00Z"}
# Not on sale, no moment yet (licence.NOT_ON_SALE): OS 2 Local for Control4, the specialty. Nothing free moved into it,
# so it is never everyone's: "on it" is a key carrying it, or Pro, which includes it.
_ADDON_NOT_ON_SALE = ("c4local", "forensics", "energy")   # forensics: part of Presence insights since 2026-11-26; energy: until published
_ADDON_LICENCES = ("free", "trial", "pro_year", "pro_pass", "pro_life", "pro_tester", "bright", "addon",
                   "lapsed_trial", "lapsed_pro", "lapsed_bright", "lapsed_addon")
_ADDON_DAYS = ("gt365", "91_365", "30_90", "lt30", "grace", "ended", "unknown")
_ADDON_NOT_SOLD = ()                # every used word is an add-on now (Advanced smart lighting is sold)
_ADDON_USED = tuple(dict.fromkeys(_ADDONS + _ADDON_NOT_SOLD))
_ADDON_MOVED = (("emergency_test", "alarm"), ("power_teams", "lighting"), ("circadian", "lighting"), ("lidar", "maps"),
                ("robot_vacuum", "vacuum"))
_ADDON_OFFER_PLACES = {"licence_card": _ADDONS, "busy_times": ("insights",), "locate": ("insights",),
                       "door_openers": ("alarm",), "emergency_test": ("alarm",), "themes": ("looks",),
                       "showcase": ("looks",), "forensics": ("insights",),
                       "power_teams": ("lighting",), "team_card": ("lighting",), "light_design": ("lighting",),
                       "vacuum_import": ("vacuum",), "features": ("vacuum",), "c4local_card": ("c4local",)}
_ADDON_REFUSAL_PLACES = tuple(p for p in _ADDON_OFFER_PLACES if p != "licence_card")   # where a feature refuses it
_ADDON_BUY_PLACES = ("licence_card", "power_teams", "team_card", "c4local_card")
_ADDON_KEY_WORDS = ("entered", "addon", "pro", "pro_from_addon", "needs_update", "invalid", "refused")
_ADDON_SALE_WHEN = ("before",) + tuple(f"sale_w{i}" for i in range(1, 7)) + ("after",)
_ADDON_SALE_CARD = ("shown", "clicked", "dismissed")
_ADDON_MARKET = (("alarm", (("alarm", "alarm panels"), ("garage", "garage openers"), ("gate", "gate openers"),
                            ("emergency", "emergency lights"))),
                 ("climate", (("temp", "temperature sensors"), ("humidity", "humidity sensors"), ("co2", "CO2 sensors"))),
                 ("lighting", (("wled", "WLED devices"), ("teams", "power teams"), ("colour_bulbs", "colour bulbs"))),
                 ("maps", ()), ("vacuum", (("vacuum", "robot vacuums"),)))
_ADDON_AUDIO = ("control4", "crestron", "savant", "russound", "nuvo", "monoprice", "xantech", "triad", "denon", "yamaha",
                "anthem", "sonos", "heos", "music_assistant", "cast", "bluesound", "linkplay", "wiim", "squeezebox", "snapcast",
                "bang_olufsen")
_ADDON_C4_OS = ("2", "3", "other", "unknown")
_ADDON_C4_ENTRY = ("loaded", "setup_error", "setup_retry", "not_loaded", "other")
_ADDON_WIFI = (("utopia", "UniFi Utopia"), ("unifi", "UniFi Network"))
_ADDON_HISTORY = ("none", "lt7d", "7_13d", "14_30d", "gt30d")


def _addons(r: dict) -> dict:
    """A report's `addons`; {} from older PadSpan, or where it is not the shape PadSpan sends (untrusted input)."""
    a = r.get("addons")
    return a if isinstance(a, dict) and isinstance(a.get("licence"), str) else {}


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}       # the receiver re-encodes an empty {} as []


def _words(v) -> list[str]:
    return [str(w) for w in v] if isinstance(v, list) else []


def _holds(a: dict, addon: str) -> bool:
    """An add-on key carries it and it has not ended: running, in its grace, or kept aside while a trial runs."""
    return _dict(a.get("held")).get(addon) not in (None, "ended") and not str(a.get("licence")).startswith("lapsed_")


def _on_pro(a: dict) -> bool:
    return str(a.get("licence")).startswith("pro_")


def _sold(addon: str, now: float) -> bool:
    """An add-on on sale at `now`: not a used word alone (_ADDON_NOT_SOLD), not without a moment yet
    (_ADDON_NOT_ON_SALE), and its moment (if any) has come."""
    start = _ADDON_ON_SALE_FROM.get(addon)
    return addon not in _ADDON_NOT_SOLD and addon not in _ADDON_NOT_ON_SALE and (start is None or now >= datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp())


def addons_section(latest: dict[str, dict], reports: list[dict], now: float | None = None) -> list[str]:
    at = time.time() if now is None else now                # what is on sale is read at this moment
    told = {iid: _addons(r) for iid, r in latest.items()}
    told = {iid: a for iid, a in told.items() if a}
    lic = Counter(str(a["licence"]) for a in told.values())
    use: Counter = Counter()
    users: dict[str, set] = defaultdict(set)
    used_by: dict[str, set] = defaultdict(set)              # add-on -> installs whose reports said it was used
    moves: dict[tuple[str, str], set] = defaultdict(set)    # (licence before, after) -> installs
    prev: dict[str, str] = {}
    for r in reports:                                       # oldest first (load reads the days in order)
        iid = r.get("install_id")
        for k, v in (r.get("usage") or {}).items():
            if str(k).startswith(("addon_", "licence:", "addons:")) and _num(v):
                use[k] += int(_num(v))
                users[k].add(iid)
        a = _addons(r)
        if not a:
            continue
        now = str(a["licence"])
        for before in {prev.get(iid), a.get("was") if a.get("was") in _ADDON_LICENCES else None} - {None, now}:
            moves[(before, now)].add(iid)
        prev[iid] = now
        for w in _words(a.get("used")):
            used_by[w].add(iid)

    def evs(names) -> str:
        return ", ".join(f"{n.rsplit(':', 1)[1]} {use[n]} ({len(users[n])} installs)" for n in names if use[n]) or "none"

    def pct(x: int, of: int) -> str:
        return f"{100 * x // of}%" if of else "-"

    out = ["Add-ons (addons: latest report per install; the funnel: usage events over the window, every report)",
           f"  installs that say: {len(told)} of {len(latest)} (older PadSpan sends no add-ons section)"]
    out.append("  licence: " + (", ".join(f"{w} {c}" for w, c in lic.most_common()) or "-"))
    out.append(f"  on an add-on key: {lic['addon']}; on Pro: {sum(c for w, c in lic.items() if w.startswith('pro_'))};"
               f" on a trial: {lic['trial']}; over a kept add-on key (a trial or a Pro invite's year):"
               f" {sum(1 for a in told.values() if a.get('kept') is True)}")
    out.append("  add-ons held, by the time they have left (installs)")
    out.append(f"    {'add-on':<11}{'held':>6}" + "".join(f"{d:>8}" for d in _ADDON_DAYS))
    for addon in _ADDONS:
        c = Counter(str(_dict(a.get("held")).get(addon)) for a in told.values())
        held = sum(c[d] for d in _ADDON_DAYS)
        if held:
            out.append(f"    {addon:<11}{held:>6}" + "".join(f"{c[d]:>8}" for d in _ADDON_DAYS))
    was = Counter((str(a["was"]), str(a["licence"])) for a in told.values() if a.get("was") in _ADDON_LICENCES)
    out.append("  licence changed since the report before, on the latest report (installs): "
               + (", ".join(f"{b} -> {n} {c}" for (b, n), c in was.most_common()) or "none"))
    out.append("  licence changes across each install's reports over the window (installs): "
               + (", ".join(f"{b} -> {n} {len(w)}" for (b, n), w in sorted(moves.items(), key=lambda kv: -len(kv[1])))
                  or "none"))

    out.append("  The funnel, per add-on and place (events over the window (installs))")
    out.append(f"    {'add-on':<11}{'place':<16}{'offers':>12}{'buy clicks':>12}{'clicks/offers':>15}")
    rows = 0
    for addon in _ADDONS:
        for place, names in _ADDON_OFFER_PLACES.items():
            o, b = f"addon_offer:{place}:{addon}", f"addon_buy:{place}:{addon}"
            if addon not in names or not (use[o] or use[b]):
                continue
            buys = place in _ADDON_BUY_PLACES
            rows += 1
            out.append(f"    {addon:<11}{place:<16}{f'{use[o]} ({len(users[o])})':>12}"
                       f"{f'{use[b]} ({len(users[b])})' if buys else '-':>12}{pct(use[b], use[o]) if buys else '-':>15}")
    if not rows:
        out.append("    none reported")
    out.append("  keys entered, and how they went: " + evs(f"addon_key:{w}" for w in _ADDON_KEY_WORDS))
    out.append("  add-ons gained: " + evs(f"addon_gained:{a}" for a in _ADDONS))
    out.append("  gained against the sale: " + evs(f"addon_gained_in:{w}" for w in _ADDON_SALE_WHEN))
    out.append("  the sale card: " + evs(f"addon_sale_card:{w}" for w in _ADDON_SALE_CARD)
               + f"; clicked per shown {pct(use['addon_sale_card:clicked'], use['addon_sale_card:shown'])}")
    # The licence's field signals (telemetry.LICENCE_EVENTS, the buy-path plan's app step, 2026-12-05).
    out.append("  the licence: " + evs(["licence:report_lock_freed", "licence:bare_answer_kept", "addons:buy_ref_opens"])
               + "; refused at the daily check: " + evs(sorted(k for k in use if k.startswith("licence:refusal:"))))

    out.append("  Offered where a feature refused it (installs over the window; of them, still without it at their latest"
               " report: no add-on key carrying it, not on Pro)")
    rows = 0
    for addon in _ADDONS:
        places = [p for p in _ADDON_REFUSAL_PLACES if addon in _ADDON_OFFER_PLACES[p]]
        who = set().union(*(users[f"addon_offer:{p}:{addon}"] for p in places))
        if not who:
            continue
        rows += 1
        latest_a = {iid: _addons(latest.get(iid) or {}) for iid in who}
        without = sum(1 for a in latest_a.values() if not (_holds(a, addon) or _on_pro(a)))
        out.append(f"    {addon:<11}{len(who):>5} installs, {without} still without it ("
                   + ", ".join(f"{p} {use[f'addon_offer:{p}:{addon}']}" for p in places if use[f"addon_offer:{p}:{addon}"]) + ")")
    if not rows:
        out.append("    none reported")

    out.append("  Used over the window, of the installs on it now (an add-on key carrying it, or Pro)")
    out.append(f"    {'add-on':<11}{'on it':>7}{'used it':>9}")
    for addon in _ADDON_USED:
        if not _sold(addon, at) and addon not in _ADDON_NOT_ON_SALE:
            on = set(told)
            note = "  not sold yet: every install that says"
        else:
            on = {iid for iid, a in told.items() if _holds(a, addon) or _on_pro(a)}
            note = "  not sold yet: Pro includes it" if not _sold(addon, at) else ""
        n_used = len(on & used_by[addon])
        out.append(f"    {addon:<11}{len(on):>7}{n_used:>9}  {pct(n_used, len(on))}{note}")

    out.append("  Moved from free (installs that had it in use when the move first ran; of them, now on the add-on it moved into)")
    for w, addon in _ADDON_MOVED:
        who = [a for a in told.values() if w in _words(a.get("moved"))]
        tail = ("not sold yet" if not _sold(addon, at) else
                f"holding {addon} {sum(1 for a in who if _holds(a, addon))}, on Pro {sum(1 for a in who if _on_pro(a))}")
        out.append(f"    {w + ' -> ' + addon:<28}{len(who):>5}  {tail}")

    mk = {iid: _dict(a.get("market")) for iid, a in told.items()}

    def on_it(who, addon: str) -> str:
        if not _sold(addon, at):
            return "not sold yet"
        return f"{sum(1 for iid in who if _holds(told[iid], addon) or _on_pro(told[iid]))} already on it"

    out.append("  The market each add-on is for (latest report per install: installs with any (devices in them, 99 = 99+))")
    for addon, keys in _ADDON_MARKET:
        bits, anyone = [], set()
        for k, label in keys:
            who = {iid for iid, m in mk.items() if (_num(m.get(k)) or 0) > 0}
            if who:
                bits.append(f"{label} {len(who)} ({sum(int(_num(mk[iid][k])) for iid in who)})")
                anyone |= who
        if addon == "maps":
            plans = {w: {iid for iid, m in mk.items() if w in _words(m.get("plans"))} for w in _PLAN_SOURCES}
            if any(plans.values()):
                bits.append("plans by source: " + " ".join(f"{w} {len(who)}" for w, who in plans.items() if who))
                anyone |= set().union(*plans.values())
            who = {iid for iid, m in mk.items() if m.get("roomplan") is True}
            if who:
                bits.append(f"RoomPlan import on {len(who)}")
                anyone |= who
        if addon == "vacuum":
            who = {iid for iid, m in mk.items() if m.get("valetudo") is True}
            if who:
                bits.append(f"Valetudo {len(who)}")
                anyone |= who
        out.append(f"    {addon}: " + (", ".join(bits) + f"; any of them {len(anyone)} installs, {on_it(anyone, addon)}"
                                       if bits else "none"))
    audio, audio_who, audio_any = Counter(), Counter(), set()
    for iid, m in mk.items():
        for s, c in _dict(m.get("audio")).items():
            if (_num(c) or 0) > 0:
                audio[str(s)] += int(_num(c))
                audio_who[str(s)] += 1
                audio_any.add(iid)
    out.append("    audio: " + (", ".join(f"{s} {c} ({audio[s]} players)" for s, c in audio_who.most_common())
                                 + f"; any of them {len(audio_any)} installs, {on_it(audio_any, 'audio')}" if audio_any else "none"))
    c4 = {iid: _dict(m.get("c4")) for iid, m in mk.items() if _dict(m.get("c4"))}
    if c4:
        out.append(f"    Control4: {len(c4)} installs, by the controller's OS and its config entry's state; the local token"
                   f" override on {sum(1 for c in c4.values() if c.get('local') is True)}")
        cells = Counter((str(c.get("os")), str(c.get("entry"))) for c in c4.values())
        out.append(f"      {'OS':<9}" + "".join(f"{e:>13}" for e in _ADDON_C4_ENTRY))
        for os_ in _ADDON_C4_OS:
            if any(cells[(os_, e)] for e in _ADDON_C4_ENTRY):
                out.append(f"      {os_:<9}" + "".join(f"{cells[(os_, e)]:>13}" for e in _ADDON_C4_ENTRY))
        os2 = {iid for iid, c in c4.items() if str(c.get("os")) == "2" and (c.get("entry") != "loaded" or c.get("local") is True)}
        out.append(f"      the OS 2 Local for Control4 market (OS 2, its entry not loaded or the local override on): {len(os2)},"
                   f" {on_it(os2, 'c4local')}")
    else:
        out.append("    Control4: none")
    wifi = {w: {iid for iid, m in mk.items() if m.get("wifi") == w} for w, _ in _ADDON_WIFI}
    out.append("    wifi: " + ", ".join(f"{label} {len(wifi[w])}" for w, label in _ADDON_WIFI)
               + f"; {on_it(set().union(*wifi.values()), 'wifi')}")
    hist = Counter(str(m.get("history")) for m in mk.values() if m.get("history") in _ADDON_HISTORY)
    out.append("    timetravel, vacation (days of history the recorder keeps): "
               + (", ".join(f"{w} {hist[w]}" for w in _ADDON_HISTORY if hist[w]) or "none"))
    return out


# Feature tips (views/tips.js, 2026-11-26). Their ids are the integration's tips.IDS (tests/test_tips.py holds this
# table to them). Each: what it needs (free, pro or an add-on's name), and how a report says its feature is in use:
#   ("feature", key)            features[key] is true          ("feature_in", key, words)  features[key] is one of them
#   ("feature_has", key, word)  word is in the list features[key]
#   ("env", key[, sub])         env[key] (or env[key][sub]) above 0
#   ("usage", word)             a usage event over the window (a word ending ":" is a prefix)
#   ("used", add-on)            the add-on is in the addons section's used
_TIP_SIGNALS: dict[str, tuple[str, tuple[tuple, ...]]] = {
    "house_3d": ("free", (("feature", "atlas_3d_enabled"),)),
    "alert_pulse": ("free", (("feature", "alert_pulse"),)),
    "shades": ("free", (("usage", "room_controls:cover"), ("usage", "house3d_show:show:room_shades"))),
    "edgecut": ("free", (("usage", "house3d_show:show:edgecut"),)),
    "room_switch": ("free", (("usage", "house3d_show:show:room_switch"), ("usage", "house3d_show:room_tap:"))),
    "lights_follow": ("free", (("feature", "lights_follow"),)),
    "yesterday_home": ("free", (("feature", "yesterday_home"),)),
    "guest_tags": ("free", (("feature", "guest_tags"),)),
    "phone_tracking": ("free", (("env", "irks"),)),
    "people_3d": ("pro", (("feature_has", "ov_3d", "people"),)),
    "tell": ("pro", (("feature", "tell"),)),
    "atlas_overview": ("pro", (("feature", "overview_atlas"),)),
    "audio": ("audio", (("used", "audio"),)),
    "alarm_arm": ("alarm", (("usage", "alarm_button:arm"), ("usage", "alarm_button:disarm"))),
    "door_openers": ("alarm", (("used", "alarm"),)),
    "wifi_coverage": ("wifi", (("usage", "tab:wifi"), ("used", "wifi"))),
    "heatmap": ("climate", (("feature", "heatmap"),)),
    "thermostats": ("climate", (("usage", "room_controls:climate"), ("usage", "house3d_show:show:room_climate"))),
    "day_replay": ("timetravel", (("used", "timetravel"),)),
    "vacation_mode": ("vacation", (("used", "vacation"),)),
    "house_presets": ("vacation", (("used", "vacation"),)),
    "themes": ("looks", (("feature_in", "theme_palette", ("graphite", "ocean", "dusk")), ("feature", "day_theme"))),
    "showcase": ("looks", (("feature", "lights_showcase"),)),
    "locate": ("insights", (("used", "insights"),)),
    "busy_times": ("insights", (("used", "insights"),)),
    "forensics": ("insights", (("feature", "forensics_enabled"),)),
    "power_teams": ("lighting", (("env", "power_teams", "n"),)),
    "wled_controls": ("lighting", (("used", "lighting"),)),
    "light_glow": ("lighting", (("feature", "lights_automorph_enabled"),)),
    "ai_plans": ("maps", (("feature", "ai_plans"),)),
    "robot_vacuum": ("vacuum", (("used", "vacuum"),)),
}
_TIP_WORDS = ("shown", "go", "not_now", "dismiss", "used_after")


def _tip_owns(r: dict, need: str) -> bool:
    """The install's latest report says it has the feature: everyone has a free one; Pro's on Pro; an add-on's on Pro or
    with an add-on key carrying it."""
    if need == "free":
        return True
    a = _addons(r)
    pro = _on_pro(a) if a else str(r.get("tier") or "") == "pro"
    return pro if need == "pro" else (pro or (bool(a) and _holds(a, need)))


def _tip_hit(sig: tuple, r: dict, usage: dict) -> bool:
    kind, key = sig[0], sig[1]
    feats, env = _dict(r.get("features")), _dict(r.get("env"))
    if kind == "feature":
        return feats.get(key) is True
    if kind == "feature_in":
        return feats.get(key) in sig[2]
    if kind == "feature_has":
        return sig[2] in _words(feats.get(key))
    if kind == "env":
        v = env.get(key)
        v = _dict(v).get(sig[2]) if len(sig) > 2 else v
        return (_num(v) or 0) > 0
    if kind == "usage":
        return any((k.startswith(key) if key.endswith(":") else k == key) and (_num(v) or 0) > 0 for k, v in usage.items())
    if kind == "used":
        return key in _words(_addons(r).get("used"))
    return False


# A tip is ranked from this many reporting installs that have its feature; fewer, and it goes after the ranked ones in
# the table's order (one or two houses say nothing about other houses).
_TIP_MIN_INSTALLS = 5


def tips_adoption(latest: dict[str, dict], reports: list[dict], exclude: set[str] | frozenset[str] = frozenset()) -> dict[str, tuple[int, int]]:
    """Each tip: (installs that have its feature, of them the ones whose reports say it is in use). `exclude`: installs
    left out (--exclude-install-id: the owner's own house)."""
    latest = {iid: r for iid, r in latest.items() if iid not in exclude}
    usage: dict[str, Counter] = defaultdict(Counter)
    for r in reports:
        if r.get("install_id") in exclude:
            continue
        for k, v in (r.get("usage") or {}).items():
            if _num(v):
                usage[r.get("install_id")][str(k)] += int(_num(v))
    out: dict[str, tuple[int, int]] = {}
    for tip, (need, sigs) in _TIP_SIGNALS.items():
        owners = [iid for iid, r in latest.items() if _tip_owns(r, need)]
        users = sum(1 for iid in owners if any(_tip_hit(s, latest[iid], usage[iid]) for s in sigs))
        out[tip] = (len(owners), users)
    return out


def tips_share(has: int, used: int) -> float:
    """The share in use, smoothed ((used + 1) / (has + 2)): one house of one is not 100%."""
    return (used + 1) / (has + 2)


def tips_rank(latest: dict[str, dict], reports: list[dict], exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """Every tip: first those with at least _TIP_MIN_INSTALLS installs that have the feature, the largest smoothed share
    in use first (tips_share); then the rest, in the table's order. Only a tie-break on the installs: they rank by fit
    to their own house first (views/tips.js rankTips)."""
    ad = tips_adoption(latest, reports, exclude)
    order = list(_TIP_SIGNALS)
    ranked = lambda t: ad[t][0] >= _TIP_MIN_INSTALLS  # noqa: E731
    return sorted(order, key=lambda t: (not ranked(t), -tips_share(*ad[t]) if ranked(t) else 0, -ad[t][0] if ranked(t) else 0, order.index(t)))


def tips_section(latest: dict[str, dict], reports: list[dict], exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    use: Counter = Counter()
    users: dict[str, set] = defaultdict(set)
    for r in reports:
        if r.get("install_id") in exclude:
            continue
        for k, v in (r.get("usage") or {}).items():
            if (str(k).startswith("tip_") or k == "tips_off") and _num(v):
                use[k] += int(_num(v))
                users[k].add(r.get("install_id"))
    ad = tips_adoption(latest, reports, exclude)
    out = ["Feature tips (usage events over the window (installs); in use: latest report per install, of those that have it;"
           f" ranked from {_TIP_MIN_INSTALLS} installs, by (used + 1) / (have + 2); --exclude-install-id left out)",
           f"  tips turned off (No more tips, or the switch): {use['tips_off']} ({len(users['tips_off'])} installs)",
           f"    {'tip':<16}" + "".join(f"{w:>12}" for w in _TIP_WORDS) + f"{'in use':>14}"]
    for tip in tips_rank(latest, reports, exclude):
        cells = "".join(f"{(str(use[f'tip_{w}:{tip}']) + ' (' + str(len(users[f'tip_{w}:{tip}'])) + ')') if use[f'tip_{w}:{tip}'] else '-':>12}"
                        for w in _TIP_WORDS)
        has, used = ad[tip]
        out.append(f"    {tip:<16}{cells}{(f'{used} of {has}' if has else '-'):>14}")
    out.append("  (listed in the ranking order --tips-out writes)")
    return out


# MQTT publishing (the owner, 2026-11-27: the opt-in pieces for MQTT testing). Installs publishing in their latest
# report (features.mqtt_publish_enabled), and over the window: rounds that reached the broker, rounds skipped while
# Home Assistant's MQTT was down (from the beta after 0.38.306), returns after it was down, failed publishes and why.
_MQTT_WORDS = ("ok", "skipped", "recovered", "failed")
_MQTT_KINDS = ("ha", "value", "other")


def mqtt_section(latest: dict[str, dict], reports: list[dict], exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    on = sorted(i for i, r in latest.items() if i not in exclude and (r.get("features") or {}).get("mqtt_publish_enabled") is True)
    per: dict[str, Counter] = defaultdict(Counter)
    for r in reports:
        i = r.get("install_id")
        if i in exclude:
            continue
        for k, v in (r.get("usage") or {}).items():
            if str(k).startswith("mqtt_publish_") and _num(v):
                per[i][str(k)[len("mqtt_publish_"):]] += int(_num(v))
    out = [f"MQTT publishing (latest report; usage over the window)",
           f"  installs publishing now                  {len(on)}  / {sum(1 for i in latest if i not in exclude)}"]
    tot = Counter()
    for c in per.values():
        tot.update(c)
    out.append("  over the window: " + ", ".join(f"{w} {tot[w]} ({sum(1 for c in per.values() if c[w])} installs)" for w in _MQTT_WORDS))
    if tot["failed"]:
        out.append("  failed, why: " + ", ".join(f"{k} {tot['failed_kind:' + k]}" for k in _MQTT_KINDS))
    rounds = tot["ok"] + tot["skipped"]
    if rounds:
        out.append(f"  rounds skipped while MQTT was down       {100 * tot['skipped'] / rounds:.1f} %  of {rounds}")
    for i, c in sorted(per.items(), key=lambda kv: -(kv[1]["failed"] + kv[1]["skipped"]))[:8]:
        if c["failed"] or c["skipped"]:
            v = (latest.get(i) or {}).get("version")
            out.append(f"    {str(i)[:6]} ({v}): " + ", ".join(f"{w} {c[w]}" for w in _MQTT_WORDS if c[w]))
    return out


# One screen up all day (2026-11-22, the owner: "get it so people want it up on one screen all the time"; one display at
# 90% or better is a dashboard adopted fully). env.top_screen of each install's latest report: the busiest single
# screen's minutes against the report's window, all hours and 07:00-23:00 in the house's time zone. A window under
# 12 hours (8 of them 07-23: a "Send a report now", a report just after the opt-in) is too short to tell and is left
# out. Older builds send no env.top_screen: their client_fps minutes, summed over all the house's screens, are set
# against a 24-hour day (16 hours for 07-23, though they are minutes of all hours), so three screens up 30% each read
# as one up 90%; those are marked summed. --exclude-install-id leaves a house out (the owner's own).
_SCREEN_UP = 0.9
_SCREEN_MIN_WINDOW = {"all": 720, "7_23": 480}
_SUMMED_DAY = {"all": 1440, "7_23": 960}


def screen_up_section(latest: dict[str, dict], exclude: set[str]) -> list[str]:
    out = ["One screen up all day (env.top_screen: the busiest single screen's minutes; latest report per install)"]
    counted = {k: [0, 0, 0] for k in ("all", "7_23")}           # up 90%+, of, too short
    summed = {k: [0, 0] for k in ("all", "7_23")}
    left_out = 0
    for iid, r in latest.items():
        if iid in exclude:
            left_out += 1
            continue
        top = (r.get("env") or {}).get("top_screen")
        if isinstance(top, dict):
            for k, (m, w) in (("all", ("min", "window_min")), ("7_23", ("min_7_23", "window_min_7_23"))):
                mins, window = _num(top.get(m)), _num(top.get(w))
                if mins is None or window is None:
                    continue
                if window < _SCREEN_MIN_WINDOW[k]:
                    counted[k][2] += 1
                    continue
                counted[k][1] += 1
                if mins >= _SCREEN_UP * window:
                    counted[k][0] += 1
            continue
        fps = sum(int(_num(v) or 0) for k, v in (r.get("usage") or {}).items() if str(k).startswith("client_fps:"))
        for k in summed:
            summed[k][1] += 1
            if fps >= _SCREEN_UP * _SUMMED_DAY[k]:
                summed[k][0] += 1
    for k, label in (("all", "whole day"), ("7_23", "07:00-23:00")):
        up, of, short = counted[k]
        out.append(f"  {'houses with one screen up 90%+, ' + label:<44} {up:>5}  / {of}"
                   f"  ({short} with a window too short to tell)")
    for k, label in (("all", "whole day"), ("7_23", "07:00-23:00")):
        up, of = summed[k]
        out.append(f"  {'older builds, summed: 90%+, ' + label:<44} {up:>5}  / {of}"
                   f"  (all screens' client_fps minutes added up, against {_SUMMED_DAY[k] // 60} h)")
    if exclude:
        out.append(f"  left out: {left_out} of {len(exclude)} excluded install ids")
    return out


# health.phones (phone_report.py): its kinds and span words in the order shown.
_PHONE_KINDS = ("iphone", "ipad", "apple_watch", "other_apple", "android", "unknown")
_SPAN_WORDS = ("lt5m", "5_15m", "15_30m", "30_60m", "1_4h", "4h_up")


def _phones(r: dict) -> dict:
    """A report's health.phones; {} for none or a stored empty one ([] after the receiver)."""
    p = (r.get("health") or {}).get("phones")
    return p if isinstance(p, dict) else {}


def _count(v) -> float:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else 0


def _dicts(v) -> list:
    return list(v.items()) if isinstance(v, dict) else []


def phones_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """iPhones: ways followed and how well (health.phones, 0.38.361+). Does
    anything but a key follow an iPhone? Per kind, way and gate (home: counted
    only while the person was home; day: all day, where nothing could tell,
    never pooled). Two units, each column labelled with its own: devices, from
    each install's last report (installs, set up, untied, heard, ended: heard
    and silent for good at the window's end, silent: never heard); and over
    every report (one a house-day) device-hours, with the share of polls fresh
    and placed in a room weighted by them, the gaps over 10 minutes per
    device-day (shown only beside fresh: a way judged by its room alone has
    none to compare), for an address the share only bridging's guess had, and
    the device-hours of devices counted and never heard (how often a way never
    worked, beside how well it worked when it did). A row an integration's
    tracker judged with no last-seen time is marked *: another standard, not
    to be compared with a key's fresh. No row is left out for being short. Then the Companion app's devices, the Apple devices on the
    air, fixed addresses misnamed, and phones followed by a rotating address:
    how long addresses lasted, and the changes the name links or MAC Rotation
    Bridging carried, or nothing did."""
    has = [r for r in latest.values() if isinstance((r.get("health") or {}).get("phones"), (dict, list))]
    out = [f"iPhones: ways followed and how well ({len(has)} installs report it)"]
    if not has:
        return out + ["  none yet (0.38.361 and later)"]
    app: Counter = Counter()
    app_inst: Counter = Counter()
    air_n = air_own = air_inst = misnamed = 0
    for r in has:
        p = _phones(r)
        for k, v in _dicts(p.get("app")):
            app[k] += _count(v)
            if k in _PHONE_KINDS and _count(v):
                app_inst[k] += 1
        a = p.get("air") if isinstance(p.get("air"), dict) else {}
        air_n += _count(a.get("apple"))
        air_own += _count(a.get("own"))
        air_inst += 1 if _count(a.get("apple")) else 0
        misnamed += _count(p.get("misnamed"))
    out.append("  Companion app devices: " + (", ".join(
        f"{k} {app[k]:g} ({app[k + '_bt_set']:g} with a Bluetooth way tied to it, {app[k + '_bt_heard']:g} of them"
        f" heard in the window; {app_inst[k]} installs)" for k in _PHONE_KINDS if app[k]) or "none"))
    out.append(f"  Apple devices on the air now (Nearby Info: iPhone, iPad, Watch or Mac): {air_n:g} in {air_inst}"
               f" installs, {air_own:g} of them the house's own")
    out.append(f"  fixed addresses named for an iPhone, iPad or Watch (never one of those): {misnamed:g}")
    out.append("  untied: no explicit link to a Companion app phone; such a phone may be counted again under gps"
               " or person (names never tie)")
    out.append("  addr: fresh is what the owner sees, its own address heard or the one a name link carried its name"
               " to; room is the engine's, which follows the first address only")
    out.append("  * judged by another standard: an integration's tracker with no last-seen time, its room shown and"
               " nothing more; not comparable with a key's fresh")
    # Devices: each install's last report.
    inst: Counter = Counter()
    set_up: Counter = Counter()
    untied: Counter = Counter()
    heard: Counter = Counter()
    silent: Counter = Counter()
    ended: Counter = Counter()
    for r in has:
        for kind, by_way in _dicts(_phones(r).get("ways")):
            for way, s in _dicts(by_way):
                if not isinstance(s, dict):
                    continue
                set_up[(kind, way)] += _count(s.get("n"))
                untied[(kind, way)] += _count(s.get("untied"))
                inst[(kind, way)] += 1 if _count(s.get("n")) else 0
                for gate in ("home", "day"):
                    if isinstance(s.get(gate), dict):
                        heard[(kind, way, gate)] += _count(s[gate].get("n"))
                        silent[(kind, way, gate)] += _count(s[gate].get("silent"))
                        ended[(kind, way, gate)] += _count(s[gate].get("ended"))
    # Device-hours, and how well, over every report, weighted by device-hours.
    hours: Counter = Counter()
    weighted: dict[str, Counter] = {k: Counter() for k in ("fresh", "room", "guess", "other")}
    weight: dict[str, Counter] = {k: Counter() for k in ("fresh", "room", "guess", "other")}
    gaps: Counter = Counter()
    silent_h: Counter = Counter()
    for r in reports:
        for kind, by_way in _dicts(_phones(r).get("ways")):
            for way, s in _dicts(by_way):
                for gate in ("home", "day"):
                    g = s.get(gate) if isinstance(s, dict) else None
                    if not isinstance(g, dict):
                        continue
                    key = (kind, way, gate)
                    h = _count(g.get("hours"))
                    hours[key] += h
                    gaps[key] += _count(g.get("gaps"))
                    silent_h[key] += _count(g.get("silent_hours"))
                    heard.setdefault(key, 0)
                    for stat in ("fresh", "room", "guess", "other"):
                        v = g.get(stat)
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            weighted[stat][key] += v * h
                            weight[stat][key] += h

    def _share(stat: str, key: tuple) -> str:
        return f"{weighted[stat][key] / weight[stat][key]:.0f}%" if weight[stat][key] else "-"

    gated = sorted(set(heard) | set(hours) | set(silent) | set(silent_h) | set(ended), key=lambda k: (
        _PHONE_KINDS.index(k[0]) if k[0] in _PHONE_KINDS else 99, k[1], ("home", "day").index(k[2])))
    out.append(f"  {'':<12} {'':<25} {'':<5} {'-- devices, each install last report --':>48}"
               f" {'-- device-hours, every report --':>58}")
    out.append(f"  {'kind':<12} {'way':<25} {'gate':<5} {'installs':>8} {'set up':>6} {'untied':>6} {'heard':>5}"
               f" {'ended':>5} {'silent':>6} {'hours':>9} {'fresh':>6} {'room':>6} {'gaps/day':>8} {'guess':>6}"
               f" {'silent h':>8}")
    shown: set = set()
    for k in gated:
        kw = k[:2]
        first = kw not in shown
        shown.add(kw)
        fresh = _share("fresh", k)
        per_day = f"{gaps[k] / (hours[k] / 24.0):.1f}" if hours[k] and fresh != "-" else "-"
        way = k[1] + ("*" if weighted["other"][k] else "")
        out.append(f"  {k[0]:<12} {way:<25} {k[2]:<5} {inst[kw] if first else '':>8}"
                   f" {f'{set_up[kw]:g}' if first else '':>6} {f'{untied[kw]:g}' if first else '':>6}"
                   f" {heard[k]:>5g} {ended[k]:>5g} {silent[k]:>6g} {hours[k]:>9.1f} {fresh:>6}"
                   f" {_share('room', k):>6} {per_day:>8} {_share('guess', k):>6} {silent_h[k]:>8.1f}")
    for kw in sorted(set(set_up) - shown, key=lambda k: (_PHONE_KINDS.index(k[0]) if k[0] in _PHONE_KINDS else 99, k[1])):
        out.append(f"  {kw[0]:<12} {kw[1]:<25} {'-':<5} {inst[kw]:>8} {set_up[kw]:>6g} {untied[kw]:>6g}")
    # Followed by a rotating address (no key), per kind and gate.
    spans: dict[tuple, Counter] = defaultdict(Counter)
    moved: dict[tuple, Counter] = defaultdict(Counter)
    for r in reports:
        for kind, by_gate in _dicts(_phones(r).get("addr")):
            for gate, d in _dicts(by_gate):
                if not isinstance(d, dict):
                    continue
                for word, n in _dicts(d.get("spans")):
                    spans[(kind, gate)][word] += _count(n)
                for stat in ("carried", "bridged", "lost"):
                    moved[(kind, gate)][stat] += _count(d.get(stat))
    out.append("  followed by a rotating address (no key): how long each address was heard, and its changes"
               " (every report)")
    for k in sorted(set(spans) | set(moved)):
        out.append(f"    {k[0]} {k[1]}: " + (", ".join(f"{w} {spans[k][w]:g}" for w in _SPAN_WORDS if spans[k][w]) or "-")
                   + f"; carried by a name link {moved[k]['carried']:g}, by MAC Rotation Bridging"
                   # An all-day row has no home signal: lost is not measured there, never a 0.
                   f" {moved[k]['bridged']:g}, lost {'-' if k[1] == 'day' else format(moved[k]['lost'], 'g')}")
    return out


# ── The opt-in made complete for the stable after 0.38.360 (2026-12-25): which channel each install runs, the sections
# for the counts the reader did not print, and the new families (telemetry.py OPTIN_COMPLETE_EVENTS). Held by
# tests/test_telemetry_optin_complete.py.
#
# The channel: env.channel (telemetry.CHANNEL_WORDS, the build's own, stamped by the release); a report from before it
# says by its version, against the versions released as stable (each release's stamped channel, read from its tag).
_CHANNELS = ("stable", "beta")
_STABLE_BEFORE_CHANNEL = frozenset({
    "0.35.0", "0.37.0",
    "0.38.5", "0.38.11", "0.38.12", "0.38.13", "0.38.20", "0.38.21", "0.38.22", "0.38.27", "0.38.28", "0.38.29",
    "0.38.36", "0.38.38", "0.38.40", "0.38.48", "0.38.82", "0.38.85", "0.38.104", "0.38.105", "0.38.122", "0.38.124",
    "0.38.135", "0.38.144", "0.38.157", "0.38.166", "0.38.199", "0.38.224", "0.38.231", "0.38.274", "0.38.303",
    "0.38.331", "0.38.332", "0.38.360"})


def channel_of(r: dict) -> str:
    """stable or beta: the report's own word, else by its version."""
    told = (r.get("env") or {}).get("channel")
    if told in _CHANNELS:
        return told
    return "stable" if str(r.get("version") or "") in _STABLE_BEFORE_CHANNEL else "beta"


def channel_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    """Installs and reports by channel, the versions of each, and how many installs said their channel themselves."""
    out = ["Channels: the stable's houses and the testers' (latest report per install; reports over the window)"]
    for ch in _CHANNELS:
        mine = {iid: r for iid, r in latest.items() if channel_of(r) == ch}
        told = sum(1 for r in mine.values() if (r.get("env") or {}).get("channel") == ch)
        vers = Counter(str(r.get("version") or "?") for r in mine.values())
        out.append(f"  {ch:<7} {len(mine):>5} installs ({told} said so themselves), "
                   f"{sum(1 for r in reports if channel_of(r) == ch):>6} reports; versions: "
                   + (", ".join(f"{v} {n}" for v, n in vers.most_common(6)) or "-"))
    return out


def _use(reports: list[dict], keys) -> tuple[Counter, dict[str, set]]:
    use: Counter = Counter()
    who: dict[str, set] = defaultdict(set)
    keys = set(keys)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            if k in keys and _num(v):
                use[k] += int(_num(v))
                who[k].add(r.get("install_id"))
    return use, who


def _labelled(title: str, reports: list[dict], rows: tuple, width: int = 44) -> list[str]:
    """A section of (key, label) rows: each count over the window and its installs, the rows not seen left out."""
    use, who = _use(reports, (k for k, _ in rows))
    return [title] + ([f"  {name:<{width}} {use[k]:>7}  {len(who[k]):>4} installs" for k, name in rows if use[k]]
                      or ["  none reported"])


def _installs_with(latest: dict[str, dict], feature: str) -> int:
    return sum(1 for r in latest.values() if (r.get("features") or {}).get(feature) is True)


# Screens (client_screen:*, telemetry.CLIENT_SCREEN, each screen once per report window; wall_screen:*, once a page
# load): the kinds of screen PadSpan runs on.
_SCREEN_KINDS = (("client_screen:kind_phone", "phones"), ("client_screen:kind_tablet", "tablets"),
                 ("client_screen:kind_desktop", "desktops"), ("client_screen:kind_large", "large screens"),
                 ("client_screen:res_lt720", "under 720p"), ("client_screen:res_720", "720p"), ("client_screen:res_1080", "1080p"),
                 ("client_screen:res_1440", "1440p"), ("client_screen:res_4k", "4K"), ("client_screen:res_5k_up", "5K and up"),
                 ("client_screen:screens_1", "one monitor"), ("client_screen:screens_2up", "two monitors or more"),
                 ("wall_screen:panel:kiosk", "the panel with ?kiosk=1 (page loads)"),
                 ("wall_screen:panel:fullscreen_idle", "the panel full screen, untouched (page loads)"),
                 ("wall_screen:atlas:kiosk", "the sidebar Atlas with ?kiosk=1 (page loads)"),
                 ("wall_screen:atlas:fullscreen_idle", "the sidebar Atlas full screen, untouched (page loads)"))


def screens_section(reports: list[dict]) -> list[str]:
    return _labelled("Screens PadSpan runs on (screens, each once per report; walls: page loads; installs)", reports, _SCREEN_KINDS)


# Sent and not printed before (the audit's B10): a radar's distance, closed doors, the non-administrator answers trimmed,
# a clean's reading kept out for another link, and the ⋯ list's Ripple links and visitors lines.
_RADAR = (("radar_distance:placed", "a radar placed the one person in its room"),
          ("radar_distance:crowd", "passed over: two or more people in its room"))
_CLOSED_DOORS = (("closed_doors:held", "a shut door turned a move far"),
                 ("closed_doors:not_alone", "a door had another way beside it (days)"))
_TRIMMED = (("nonadmin_trimmed", "answers to a non-administrator trimmed"),)
_SHOW_LINES = (("house3d_show:show:ripple_links", "Ripple's links ticked"), ("house3d_show:hide:ripple_links", "Ripple's links unticked"),
               ("house3d_show:show:visitors", "visitors card ticked"), ("house3d_show:hide:visitors", "visitors card unticked"))


def sent_unread_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    radars = sum(1 for r in latest.values() if _num((r.get("env") or {}).get("radars_linked")))
    return (_labelled(f"A radar's distance: {radars} installs with a radar linked (events; installs)", reports, _RADAR)
            + _labelled(f"Closed doors are walls: on in {_installs_with(latest, 'closed_doors')} installs (events; installs)",
                        reports, _CLOSED_DOORS)
            + _labelled(f"Enhanced security: on in {_installs_with(latest, 'enhanced_security')} installs (events; installs)",
                        reports, _TRIMMED)
            + _labelled("The ⋯ list's Ripple links and visitors lines (events; installs)", reports, _SHOW_LINES))


# What a robovac clean may teach, the one rule (telemetry.ROBOT_RULE_WORDS, and link_refused): once a clean each.
_CLEAN_RULE = (("robot_dwell:signal_cut_tag_off", "tag came off: signal map cut at the last reading with it on"),
               ("robot_dwell:dock_left_out", "of those, dock readings left out"),
               ("robot_dwell:begun_under_alarm", "begun under the standing alarm: counts from back on"),
               ("robot_dwell:link_refused", "a reading kept out: recorded through another link"))


def clean_rule_section(reports: list[dict]) -> list[str]:
    return _labelled("What a robovac clean may teach, the one rule (cleans; installs)", reports, _CLEAN_RULE, 60)


# Backups before presses that change calibration (telemetry.CAL_BACKUP_EVENTS): each should stay near none.
_CAL_BACKUP = (("cal_backup:refused", "a press refused: calibration's backup failed"),
               ("cal_backup:map_delete_refused", "of them, a map's delete"),
               ("cal_backup:undo_refused", "of them, a robovac's Undo"),
               ("cal_backup:map_delete_not_loaded", "a map's delete refused: calibration loading"))


def cal_backup_section(reports: list[dict]) -> list[str]:
    return _labelled("Backups before calibration changes: presses refused (events; installs)", reports, _CAL_BACKUP)


# The held-out test (env.heldout, heldout.report_buckets), latest report per install: which method won, and how many
# spots each could not place, in bands.
_HELDOUT_BANDS = ("0", "1_2", "3_5", "6_10", "gt10")


# Its bands in their own order (heldout.py ROOM_BUCKETS, MEDIAN_BUCKETS, COUNT_BUCKETS), not as strings.
_HELD_BANDS = ("lt50", "50_70", "70_85", "85_95", "ge95", "0", "lt1", "1_2", "2_3", "3_5", "ge5", "6_10", "gt10")


def _held_band(kv: tuple[str, int]) -> tuple[int, str]:
    return (_HELD_BANDS.index(kv[0]) if kv[0] in _HELD_BANDS else len(_HELD_BANDS), kv[0])


def heldout_section(latest: dict[str, dict]) -> list[str]:
    told = [h for h in ((r.get("env") or {}).get("heldout") for r in latest.values()) if isinstance(h, dict) and h]
    out = [f"The house's own held-out test: {len(told)} installs (env.heldout, latest report per install)"]
    if not told:
        return out + ["  none reported"]
    out.append("  better: " + ", ".join(f"{w} {sum(1 for h in told if h.get('better') == w)}" for w in ("knn", "spatial", "tie")))
    for key, name in (("knn_room", "k-NN rooms right"), ("sp_room", "spatial rooms right"), ("knn_med", "k-NN median m"),
                      ("sp_med", "spatial median m"), ("knn_unplaced", "k-NN spots not placed"),
                      ("sp_unplaced", "spatial spots not placed"), ("untest", "rooms not testable"),
                      ("disagree", "spots against their drawing")):
        c = Counter(str(h[key]) for h in told if key in h)
        if c:
            out.append(f"  {name:<28} " + ", ".join(f"{b} {n}" for b, n in sorted(c.items(), key=_held_band)))
    return out


# The new families (telemetry.py OPTIN_COMPLETE_EVENTS).
_LAYOUT_SRC = (("atlas_layout_src:house", "the house's setting"), ("atlas_layout_src:link", "this screen's own ?layout="))
_OVERVIEW_TURN = (("overview_turn:pressed", "⟳ 90° pressed"), ("overview_turn:opened_turned", "Overview opened turned (page loads)"),
                  ("overview_turn:tracker_turned", "Live Tracker drawn turned (page loads)"))
_KEY_READER = tuple((f"key_reader:{w}", w.replace("_", " ")) for w in (
    "armed", "offer", "offer_verified", "offer_refused_not_armed", "offer_refused_invalid", "offer_refused_not_an_irk",
    "saved", "saved_again", "save_backup_failed", "save_refused", "person_new", "tracker_now", "tracker_later",
    "tracker_none", "tracker_given", "board_armed", "board_refused_offline", "board_profile_set", "board_advertising_on",
    "board_identity_refreshed", "board_offer", "board_offer_verified", "board_no_irk", "board_problem", "board_restored",
    "board_stop_put_back", "board_stop_cut", "pasted_offer", "pasted_offer_keychain", "pasted_refused"))
_IPHONE_APP = ((("app_page:opened", "the app's page opened (page loads)"),)
               + tuple((f"lidar_walk:{w}", "walk: " + w.replace("_", " ")) for w in (
                   "started", "start_refused_no_scan", "start_refused_not_placed", "start_refused_unknown_device",
                   "saved_1_5", "saved_6_20", "saved_21_up", "saved_none", "off_floor", "stop_refused_not_ready",
                   "stop_refused_not_placed", "stop_refused_no_scan", "backup_failed", "ended_silent", "ended_replaced",
                   "ended_failed", "arkit_read", "start_refused_line_up_here", "stop_refused_line_up_here"))
               + (("robot_cleanup:walk_removed", "a LiDAR walk removed on the Cleanup card"),))
_ID_RENAME = (("id_rename:renamed", "entities renamed"), ("id_rename:aside", "entities set aside"),
              ("id_rename:devices", "devices changed"))
_HOUSE_NOTICE = tuple((f"house_notice:{k}:{r}", f"{k}: {r}") for k in ("alarm", "robovac", "vacation")
                      for r in ("sent", "shown", "none", "later"))
OPTIN_COMPLETE_KEYS = frozenset(k for rows in (_LAYOUT_SRC, _OVERVIEW_TURN, _KEY_READER, _IPHONE_APP, _CAL_BACKUP, _ID_RENAME,
                                               _HOUSE_NOTICE) for k, _ in rows)


def optin_complete_section(latest: dict[str, dict], reports: list[dict]) -> list[str]:
    homes = sum(1 for r in latest.values() if "homes" in ((r.get("features") or {}).get("ov_atlas") or []))
    keys = sum(1 for r in latest.values() if _num(((r.get("health") or {}).get("irks_by_source") or {}).get("key_reader")))
    out = (_labelled(f"Where a page's Atlas layout came from; regrouped as the house's setting in {homes} installs "
                     "(page loads; installs)", reports, _LAYOUT_SRC)
           + _labelled("The Overview's ⟳ 90° (events; installs)", reports, _OVERVIEW_TURN)
           + _labelled(f"The key reader (a spare iPhone): {keys} installs with keys it saved (events; installs)", reports,
                       _KEY_READER)
           + _labelled("The iPhone app: its page, Walk for true positions (events; installs)", reports, _IPHONE_APP)
           + cal_backup_section(reports)
           + _labelled("Phones' entities moved off ids made from their keys, once (counts; installs)", reports, _ID_RENAME)
           + _labelled("Notices about the house: what came of each, once a notice (shown: only Home Assistant's notification at its "
                       "first say (an alarm's may reach its places later); none: nobody; "
                       "later: it waited, and what came of it is counted too) (events; installs)",
                       reports, _HOUSE_NOTICE))
    dropped = [(iid, r) for iid, r in latest.items() if _num((r.get("health") or {}).get("usage_dropped"))]
    out.append(f"Reports too full for every usage count: {len(dropped)} installs (health.usage_dropped, latest report)")
    return out


def optin_sections(latest: dict[str, dict], reports: list[dict]) -> list[list[str]]:
    """Every section of this block, in the order main prints them."""
    return [channel_section(latest, reports), screens_section(reports), sent_unread_section(latest, reports),
            clean_rule_section(reports), heldout_section(latest), optin_complete_section(latest, reports)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dir")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--exclude-install-id", action="append", default=[], metavar="ID",
                    help="leave this install out of the one-screen line and the tips' ranking (the owner's own house); may be repeated")
    ap.add_argument("--tips-out", metavar="FILE",
                    help="also write the feature tips' ranking here, as {\"tips\": [ids]} (server/version.php merges it)")
    ap.add_argument("--channel", choices=_CHANNELS,
                    help="only the installs on this channel (stable or beta; channel_of): every section, the headline and the --tips-out "
                         "ranking too, but not the new installs (all history)")
    a = ap.parse_args()
    rows, reports = load(Path(a.dir), a.days)
    if a.channel:
        rows = {k: r for k, r in rows.items() if channel_of(r) == a.channel}
        reports = [r for r in reports if channel_of(r) == a.channel]
    if not rows:
        print("no reports")
        return 0
    latest: dict[str, dict] = {}
    # An install's removal report carries nothing about the house: it marks
    # the install removed and leaves its last real report as the latest. A
    # report after it means PadSpan was put back.
    removed: set[str] = set()
    for (iid, _day), r in sorted(rows.items(), key=lambda kv: kv[0][1]):
        if was_removed(r):
            removed.add(iid)
            if iid in latest:
                continue
        else:
            removed.discard(iid)
        latest[iid] = r
    n = len(latest)
    print(f"{n} installs, {len(rows)} install-days, last {a.days} days"
          + (f", {a.channel} only" if a.channel else "")
          + " (" + ", ".join(f"{ch} {sum(1 for r in latest.values() if channel_of(r) == ch)}" for ch in _CHANNELS) + ")\n")
    for line in new_installs_section(Path(a.dir), date.today()):
        print(line)
    print()
    for line in heard_section(latest):
        print(line)
    print()
    for line in purpose_section(latest):
        print(line)
    print()
    for line in security_ask_section(latest):
        print(line)
    print()
    for line in context_section(latest, removed):
        print(line)
    print()
    for line in mapping_section(rows, reports):
        print(line)
    print()
    for line in scan_correct_section(reports):
        print(line)
    print()
    for line in scan_history_section(reports):
        print(line)
    print()
    for line in house_shape_section(latest, reports):
        print(line)
    print()
    for line in radio_verify_section(reports):
        print(line)
    print()
    for line in compass_card_section(reports):
        print(line)
    print()
    for line in la3d_bar_section(reports):
        print(line)
    print()
    for line in name_layout_section(reports):
        print(line)
    print()
    for line in overview_ui_section(reports):
        print(line)
    print()
    for line in small_rooms_section(reports):
        print(line)
    print()
    for line in atlas_rail_section(reports):
        print(line)
    print()
    for line in atlas_homes_section(reports):
        print(line)
    print()
    for line in atlas_controls_section(reports, set(a.exclude_install_id)):
        print(line)
    print()
    for line in clean_no_backup_section(reports):
        print(line)
    print()
    for line in ripple_links_section(latest):
        print(line)
    print()
    for line in parked_outside_section(latest, reports):
        print(line)
    print()
    for line in alerts_waiting_section(latest):
        print(line)
    print()
    for line in alert_counts_section(latest, reports):
        print(line)
    print()
    for line in phone_tags_section(latest, reports):
        print(line)
    print()
    for line in held_readings_section(latest, reports):
        print(line)
    print()
    for line in floor_unsure_section(reports):
        print(line)
    print()
    for line in preset_bar_section(reports):
        print(line)
    print()
    for line in plans_section(latest):
        print(line)
    print()
    for line in room_connections_section(latest, reports):
        print(line)
    print()
    for line in power_teams_section(latest, reports):
        print(line)
    print()
    for line in room_rules_section(latest, reports):
        print(line)
    print()
    for line in linked_doors_section(latest, reports):
        print(line)
    print()
    for line in addons_section(latest, reports):
        print(line)
    print()
    for line in tips_section(latest, reports, set(a.exclude_install_id)):
        print(line)
    print()
    for line in mqtt_section(latest, reports, set(a.exclude_install_id)):
        print(line)
    print()
    if a.tips_out:
        # Tip ids only: nothing about any install goes into the file the update check hands out.
        tips_file = Path(a.tips_out)
        tmp = tips_file.with_name(tips_file.name + ".tmp")
        tmp.write_text(json.dumps({"tips": tips_rank(latest, reports, set(a.exclude_install_id))}) + "\n", encoding="utf-8")
        tmp.replace(tips_file)
    for line in screen_up_section(latest, set(a.exclude_install_id)):
        print(line)
    print()
    for sec in optin_sections(latest, reports):
        for line in sec:
            print(line)
        print()

    def dist(title, key):
        c = Counter(key(r) for r in latest.values())
        print(title)
        for k, v in c.most_common():
            print(f"  {str(k):<28} {v:>4}")
        print()

    dist("Versions", lambda r: f"{r.get('version')} ({channel_of(r)})")
    dist("Edition / tier", lambda r: f"{r.get('edition')}/{r.get('tier')}")
    dist("Home Assistant", lambda r: r.get("ha_version"))
    dist("Country", lambda r: r.get("country") or "?")
    dist("Language", lambda r: r.get("language") or "?")
    for k, edges in _ENV_BUCKETS:
        dist(f"env.{k}", lambda r, k=k, edges=edges: _bucket(int((r.get("env") or {}).get(k) or 0), edges))

    integ: Counter = Counter()
    for r in latest.values():
        for name, cnt in ((r.get("env") or {}).get("integrations") or {}).items():
            if cnt:
                integ[name] += 1
    print("Integrations present (installs)")
    for k, v in integ.most_common():
        print(f"  {k:<28} {v:>4}")
    print()

    feat: Counter = Counter()
    enums: dict[str, Counter] = defaultdict(Counter)
    for r in latest.values():
        for k, v in (r.get("features") or {}).items():
            if k == "beacon_auto_calibrate":
                # On for every house until December 2026: an older version's plain on is nobody's choice. A newer one
                # says whose it is, features.auto_points (telemetry.py AUTO_POINTS_WORDS), counted as a word below.
                enums["auto_points"]["was the default" if v is True else "off"] += 1
            elif v is True:
                feat[k] += 1
            elif isinstance(v, str):
                enums[k][v] += 1
            elif isinstance(v, list) and k.startswith("ov_"):   # 0.38.162: changed settings only
                for w in v:
                    enums[k][str(w)] += 1
        for one in ((r.get("env") or {}).get("screens") or []):   # houses with 2+ screens
            for w in (one if isinstance(one, list) else []):
                enums["screen"][str(w)] += 1
    print("Feature switches ON (installs)")
    for k, v in feat.most_common():
        print(f"  {k:<36} {v:>4}  ({100 * v // n}%)")
    for k, c in enums.items():
        print(f"  {k}: " + ", ".join(f"{a}={b}" for a, b in c.most_common()))
    print()

    # Vacation Mode (0.38.171, env.vacation): installs that used it, by word.
    vac: dict[str, Counter] = defaultdict(Counter)
    for r in latest.values():
        for k, v in ((r.get("env") or {}).get("vacation") or {}).items():
            vac[k][str(v)] += 1
    if vac:
        print(f"Vacation Mode ({sum(vac['on'].values())} installs that used it)")
        for k, c in vac.items():
            print(f"  {k}: " + ", ".join(f"{a}={b}" for a, b in c.most_common()))
        print()

    usage: Counter = Counter()
    usage_installs: dict[str, set] = defaultdict(set)
    for r in reports:
        for k, v in (r.get("usage") or {}).items():
            usage[k] += int(v or 0)
            usage_installs[k].add(r.get("install_id"))
    print("Usage (events over the window; installs that used it at all)")
    for k, v in [kv for kv in usage.most_common() if not kv[0].startswith(("ui_error", "weather_"))][:60]:
        print(f"  {k:<36} {v:>7}  {len(usage_installs[k]):>4} installs")
    print()

    # Atlas outdoor weather (views/atlas_weather.js, telemetry.py
    # WEATHER_EVENTS). Every name is counted once per page load, so the
    # numbers are page loads; the installs are those whose reports carried
    # it. Errors mean that page drew no weather (the map was unaffected) —
    # except source: a chosen entity no longer exists (a fallback may draw);
    # the sources say whether the fallbacks work outside Canada. Notes
    # (0.38.142+): a wet rain sensor overruled by a clear sky (dew, not rain);
    # a leak detector chosen as the warning entity, ignored; a rain sensor
    # that has stopped reporting; one stuck on wet (wet for hours while the
    # weather entity says it is not).
    print("Atlas weather (page loads; installs)")
    any_wx = False
    for prefix, title in (("weather_error:", "errors, per kind (no weather drawn; source: a chosen entity is gone)"),
                          ("weather_shown:", "shown, per state"),
                          ("weather_source:", "decided by, per source"),
                          ("weather_note:", "set aside (sensor_overruled: wet sensor, clear sky; warning_ignored: a leak detector; sensor_stale: a rain sensor stopped reporting; sensor_stuck: a rain sensor wet for hours, forecast dry)")):
        rows = sorted(((k, v) for k, v in usage.items() if k.startswith(prefix)),
                      key=lambda kv: (-len(usage_installs[kv[0]]), -kv[1], kv[0]))
        if not rows:
            continue
        any_wx = True
        print(f"  {title}")
        for k, v in rows:
            print(f"    {k[len(prefix):]:<34} {v:>7}  {len(usage_installs[k]):>4} installs")
    if not any_wx:
        print("  none reported")
    print()

    # "Tap a light to switch it" (views/live_aboard_show.js light_taps, on
    # unless a screen unticks it in ⋯): unticked on a screen, ticked again, a
    # light switched by a tap in 3D, a tap Home Assistant refused
    # (telemetry.py HOUSE3D_SHOW_EVENTS); and ⋯ opened on the flat Map.
    print("Tap a light to switch it, and the flat Map's ⋯ (events over the window; installs)")
    taps = [(k, usage.get(k, 0)) for k in ("house3d_show:hide:light_taps", "house3d_show:show:light_taps", "house3d_show:light_tap:ok",
                                           "house3d_show:light_tap:failed", "house3d_show:opened:flat")]
    for k, v in taps:
        if v:
            print(f"  {k[len('house3d_show:'):]:<34} {v:>7}  {len(usage_installs[k]):>4} installs")
    if not any(v for _, v in taps):
        print("  none reported")
    print()

    # Uncaught panel errors (telemetry.py UI_ERRORS). A build that names the
    # module that threw always sends ui_error_while:<tab> beside it; a report
    # with ui_error:* and no ui_error_while:* is from a build that counted ANY
    # error on the page — Home Assistant's, other cards' — under the tab that
    # was open. Those are kept apart: they say nothing about PadSpan's code.
    by_mod: Counter = Counter()
    by_tab: Counter = Counter()
    by_old: Counter = Counter()
    by_where: Counter = Counter()       # kind:<kind> and at:<module>:<line>
    ins: dict[str, set] = defaultdict(set)
    for r in reports:
        u = r.get("usage") or {}
        errs = {k: int(v or 0) for k, v in u.items() if k.startswith("ui_error")}
        if not errs:
            continue
        new_style = any(k.startswith("ui_error_while:") for k in errs)
        for k, v in errs.items():
            if k.startswith("ui_error_while:"):
                key, c = "while:" + k.split(":", 1)[1], by_tab
            elif k.startswith(("ui_error_kind:", "ui_error_at:")):     # 0.38.177
                key, c = k[len("ui_error_"):], by_where
            elif new_style:
                key, c = "mod:" + k.split(":", 1)[1], by_mod
            else:
                key, c = "old:" + k.split(":", 1)[1], by_old
            c[key] += v
            ins[key].add(r.get("install_id"))
    if by_mod or by_old:
        print("Panel errors — PadSpan code on the stack, by the module that threw (installs)")
        for k, v in by_mod.most_common():
            print(f"  {k[4:]:<36} {v:>7}  {len(ins[k]):>4} installs")
        if by_tab:
            print("  ...the tab on screen when they did")
            for k, v in by_tab.most_common():
                print(f"    {k[6:]:<34} {v:>7}  {len(ins[k]):>4} installs")
        if by_where:
            print("  ...what kind, and where in PadSpan's code (0.38.177+)")
            for k, v in sorted(by_where.items(), key=lambda kv: (not kv[0].startswith("kind:"), -kv[1])):
                print(f"    {k:<34} {v:>7}  {len(ins[k]):>4} installs")
        if by_old:
            print("  older builds: ANY error on the page, by the tab open (not necessarily PadSpan's)")
            for k, v in by_old.most_common():
                print(f"    {k[4:]:<34} {v:>7}  {len(ins[k]):>4} installs")
        print()

    # Apple Find My tags (findmy.py): is following them on, would it matter,
    # and how well does it follow. The rate counts only the hand-overs the
    # matcher had a real chance at — a right link, one too close to call,
    # one turned down by the timing rule where the tag was — so a link later
    # undone is taken out altogether (a wrong link, caught, was no hand-over
    # due; a tag back on its day key undoes none), and the share of links
    # undone is its own line. "Elsewhere" (another device's change at that
    # moment, or the tag carried off as it changed) and "no candidate" (left
    # range) are shown beside it. A report leaves zeros out; with no
    # `findmy` at all it is from before 0.38.81 — kept out of every line but
    # its own, so "none" and "0" are read against installs that could say.
    # An empty one is an install with nothing found, stored as [] (the
    # receiver's json_decode(..., true) and json_encode turn {} into []).
    fm: dict[str, Counter] = defaultdict(Counter)
    fm_live = fm_carried = fm_reporting = on_air = bridging = 0
    older = older_bridging = 0
    for r in latest.values():
        env = r.get("env") or {}
        on = (r.get("features") or {}).get("mac_rotation_bridging") is True
        if "findmy" not in env:
            older += 1
            older_bridging += int(on)
            continue
        v = env["findmy"] or {}
        fm_reporting += 1
        bridging += int(on)
        for part in ("on_air", "separated", "tracked"):
            for k, c in (v.get(part) or {}).items():
                fm[part][k] += int(c or 0)
        fm_live += int(v.get("tracked_live") or 0)
        fm_carried += int(v.get("tracked_carried") or 0)
        on_air += 1 if any(int(c or 0) for c in (v.get("on_air") or {}).values()) else 0
    links, amb, late = usage["findmy_linked"], usage["findmy_missed_ambiguous"], usage["findmy_missed_late"]
    undone = usage["findmy_moved_back_addrs"] + usage["findmy_not_this_tag"]
    right = max(0, links - undone)
    tried = right + amb + late
    print("Find My (AirTag) tools")
    print(f"  {'installs with bridging on':<36} {bridging:>7}  / {fm_reporting} that report Find My")
    print(f"  {'installs from before Find My reports':<36} {older:>7}  ({older_bridging} with bridging on)")
    print(f"  {'installs with Find My on the air':<36} {on_air:>7}  / {fm_reporting} that report it")
    print("  addresses on the air now: " + (", ".join(f"{k} {v} ({fm['separated'][k]} away from owner)"
                                                    for k, v in sorted(fm["on_air"].items()) if v) or "-"))
    print("  tags followed: " + (", ".join(f"{k} {v}" for k, v in sorted(fm["tracked"].items()) if v) or "none")
          + f"; {fm_live} on the air, {fm_carried} carried to a new address")
    print(f"  {'hand-overs followed (links)':<36} {links:>7}  ({usage['findmy_linked_slow']} took over 2 min)")
    print(f"  {'not followed: ambiguous':<36} {amb:>7}")
    print(f"  {'not followed: late, where it was':<36} {late:>7}")
    print(f"  {'not followed: new address elsewhere':<36} {usage['findmy_missed_elsewhere']:>7}  (not in the rate)")
    print(f"  {'not followed: no candidate':<36} {usage['findmy_missed_no_candidate']:>7}  (left range; not in the rate)")
    print(f"  {'wrong links undone by themselves':<36} {usage['findmy_moved_back']:>7}"
          f"  ({usage['findmy_moved_back_addrs']} links)")
    print(f"  {'wrong links undone by a person':<36} {usage['findmy_not_this_tag']:>7}")
    print(f"  {'back on the day key (expected)':<36} {usage['findmy_back_on_day_key']:>7}")
    rate = f"{100 * right // tried}%" if tried else "n/a"
    print(f"  {'follow rate':<36} {rate:>7}  (links - undone) / (links - undone + ambiguous + late)")
    wrong = f"{100 * undone // links}%" if links else "n/a"
    print(f"  {'wrong links (undone) per link':<36} {wrong:>7}  undone / links")
    print()

    for line in phones_section(latest, reports):
        print(line)
    print()

    for line in load_section(latest, reports):
        print(line)
    print()

    for line in memory_section(latest, reports):
        print(line)
    print()

    for line in graphics_section(reports):
        print(line)
    print()

    for line in temp_section(latest):
        print(line)
    print()

    for sec in (snapshot_section, steadiness_section, receivers_section, setup_section, occupancy_section):
        for line in sec(latest):
            print(line)
        print()

    h: dict[str, int] = defaultdict(int)
    for r in latest.values():
        for k, v in (r.get("health") or {}).items():
            if isinstance(v, bool):
                h[k] += 1 if v else 0
            elif isinstance(v, (int, float)) and v:
                h[k + "(>0)"] += 1
    print("Health (installs where true / >0)")
    for k in sorted(h):
        print(f"  {k:<28} {h[k]:>4} / {n}")
    print()

    err: Counter = Counter()
    err_installs: dict[str, set] = defaultdict(set)
    err_by: dict[tuple[str, str], set] = defaultdict(set)      # (module, channel) -> installs
    for r in reports:
        for k, v in (r.get("errors") or {}).items():
            err[k] += int(v or 0)
            err_installs[k].add(r.get("install_id"))
            err_by[(k, channel_of(r))].add(r.get("install_id"))
    print("WARNING/ERROR by module (lines over the window; installs affected, and of them on stable / beta) — the fix list")
    for k, v in sorted(err.items(), key=lambda kv: (-len(err_installs[kv[0]]), -kv[1])):
        print(f"  {k:<40} {v:>7}  {len(err_installs[k]):>4} installs"
              f"  ({len(err_by[(k, 'stable')])} stable / {len(err_by[(k, 'beta')])} beta)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
