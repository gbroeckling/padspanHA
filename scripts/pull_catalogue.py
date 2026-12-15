#!/usr/bin/env python
"""Pull the licence server's price list into tests/fixtures/catalogue.json.

    python scripts/pull_catalogue.py                        # from https://traks.ca/license/?action=catalogue
    python scripts/pull_catalogue.py --dump FILE            # from a `php license/index.php --catalogue` dump
    python scripts/pull_catalogue.py --dump FILE --at 2026-12-16T08:00:00Z   # ... as the list shows it at that moment

WHY THIS EXISTS
Every buy button on padspan.traks.ca is a Buy link (traks.ca/license/?action=buy&item=...): the licence server sends
the buyer on to PayPal at that moment's price, or says the item isn't on sale now. So the prices live in one place, the
server's price list, and the site only shows them. This file is the repo's copy of PadSpan's part of that list:

  * tests/test_catalogue.py holds every Buy link's item and every price the site shows to it, at each of its dates;
  * scripts/deploy_site.py refuses to deploy while the live list differs from it, so a page never goes up beside a
    list it wasn't tested against.

PULL IT AGAIN from the live server:

  * on December 9, 2026, the day the site's Buy links go live. Until then the file is made from the licence
    server's step 13g file, which was not live when the Buy links were built: `php license/index.php --catalogue`
    on traks-license-server feat/step13g 6f745af (license/index.php md5 cf7fabe77011), through --dump;
  * on December 16, 2026, after 08:00 UTC: from then the public list shows the Boxing Day window;
  * whenever the server's list changes. Run the suite after each pull; the deploy needs the new file on origin/main.

The public list hides a window until its public_from; --dump does the same for the moment given by --at (now, unless
given), and keeps the four public fields of each window. A window added to the fixture ahead of that moment carries its
public_from there, as the server's own file has it, and shown() leaves it out until then. The other products the server sells are left out.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import urllib.request
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "catalogue.json"
URL = "https://traks.ca/license/?action=catalogue"
ABOUT = [
    "PadSpan's part of the licence server's public price list (https://traks.ca/license/?action=catalogue), written by",
    "scripts/pull_catalogue.py. tests/test_catalogue.py holds the site's Buy links and prices to it, and",
    "scripts/deploy_site.py refuses to deploy while the live list differs from it.",
    "Pull it again from the live server on December 9, 2026 (the day the site's Buy links go live), on December 16, 2026",
    "after 08:00 UTC (the list then shows the Boxing Day window), and whenever the server's list changes.",
]


USAGE = ("usage: pull_catalogue.py                                           the live list\n"
         "       pull_catalogue.py --dump FILE [--at 2026-12-16T08:00:00Z]   a dump of php license/index.php --catalogue\n"
         "nothing was written")


def get(url: str) -> dict:
    """A JSON answer of the licence server's. Each of its answers starts with a UTF-8 byte order mark."""
    req = urllib.request.Request(url, headers={"User-Agent": "padspan-deploy"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8-sig"))


def padspan(catalogue: dict) -> dict:
    """PadSpan's items of a price list: the server sells other products too, which no page here does."""
    return {"v": catalogue["v"], "items": {k: v for k, v in catalogue["items"].items() if v.get("product") == "padspan"}}


def _ts(iso: str) -> float:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def public(dump: dict, at: float) -> dict:
    """A --catalogue dump (every window, every field) as ?action=catalogue shows it at moment `at`: a window whose
    public_from has not come is hidden, and each window keeps its from, until, cad and tag."""
    items = {}
    for name, item in dump["items"].items():
        windows = [{k: w[k] for k in ("from", "until", "cad", "tag")} for w in item["windows"]
                   if not (w.get("public_from") and at < _ts(w["public_from"]))]
        items[name] = {**item, "windows": windows}
    return {"v": dump["v"], "items": items}


def live() -> dict:
    """PadSpan's part of the live public list."""
    return padspan(get(URL))


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["catalogue"]


def shown(at: float | None = None) -> dict:
    """The repo's copy as the public list shows it at moment `at` (now, unless given): what the live list must be. The copy
    may hold a window before the list shows it (its public_from still to come), so that the pages selling it are tested,
    and can go up, ahead of their day (2026-12-15: the Boxing Day pages, the evening before)."""
    return public(fixture(), datetime.now(timezone.utc).timestamp() if at is None else at)


def main() -> None:
    # This rewrites the list the deploy is held to, so a word it doesn't know (a typo, --help) writes nothing.
    args = sys.argv[1:]
    found: dict[str, str] = {}
    while args:
        if args[0] not in ("--dump", "--at") or args[0] in found or len(args) < 2 or args[1].startswith("--"):
            raise SystemExit(USAGE)
        found[args[0]], args = args[1], args[2:]
    if "--at" in found and ("--dump" not in found or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", found["--at"])):
        raise SystemExit(USAGE)

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if "--dump" in found:
        at = found.get("--at") or now
        dump = json.loads(pathlib.Path(found["--dump"]).read_text(encoding="utf-8-sig"))
        catalogue = padspan(public(dump, _ts(at)))
        source = f"php license/index.php --catalogue ({pathlib.Path(found['--dump']).name}), as ?action=catalogue shows it at {at}"
    else:
        catalogue = live()
        source = f"{URL} at {now}"
    if not catalogue["items"]:
        raise SystemExit("the list has no PadSpan item: nothing written")
    changed = not FIXTURE.is_file() or fixture() != catalogue
    FIXTURE.write_text(json.dumps({"about": ABOUT, "source": source, "catalogue": catalogue}, ensure_ascii=False, indent=1) + "\n",
                       encoding="utf-8")
    print(f"{len(catalogue['items'])} PadSpan item(s) from {source}")
    print(f"wrote {FIXTURE.relative_to(ROOT).as_posix()}: the list {'CHANGED' if changed else 'is the same as before'}")


if __name__ == "__main__":
    main()
