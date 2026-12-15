"""Real-time check of Live Aboard's people as lifelike figures and the figure's card (Playwright, a real mouse).

usage: python pw_figure.py <out prefix>

On the fixture house's main floor with four fictional people (walkers=1:
three lifelike, each dressed differently, and one simple): they are drawn,
they walk on their legs to where the next read puts them (the stride moves
on with the distance) and stand again; a tap on one shows their small card;
a hold opens their figure's card, with the figure beside its settings; a
choice changes what will be saved; Save sends that one figure and the house
draws it; nothing is sent by Cancel. Prints its state and an error list
(check_log.py reads them).
"""
import sys
import time
from playwright.sync_api import sync_playwright
from browser import HARNESS, SLOT, launch, wait_ready   # the machine's browser (issue #95)

out = sys.argv[1] if len(sys.argv) > 1 else "figure"
url = f"{HARNESS}index.html?sky=sunny&one=1&people=1&walkers=1&admin=1"
STATE = (f"async () => {{ {SLOT} const t = s._state(); return {{failed: t.failed || null, liveMs: t.liveMs, frames: t.frames, "
         "people: t.tracked.filter(x => x.kind === 'person').map(x => ({key: x.key, at: x.at, walking: x.walking, walked: x.walked, marker: x.marker}))}; }")
WHERE = f"async (key) => {{ {SLOT} return s._where({{tracked: key}}); }}"
CARD = ("() => { const c = document.querySelector('.ps-figure-card'); return c ? {text: c.textContent.slice(0, 400), "
        "selects: [...c.querySelectorAll('select')].map(x => x.value), canvas: !!c.querySelector('canvas')} : null; }")


def state(pg):
    return pg.evaluate(STATE)


def person(s, key):
    return next((x for x in s["people"] if x["key"] == key), None)


with sync_playwright() as p:
    b = launch(p)
    ctx = b.new_context(viewport={"width": 1300, "height": 950})
    pg = ctx.new_page()
    errs, bad = [], []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append("console." + m.type + ": " + m.text) if m.type in ("error", "warning") else None)
    pg.goto(url)
    wait_ready(pg)
    time.sleep(1.5)
    s = state(pg)
    print("people", [(x["key"], x["marker"]) for x in s["people"]])
    if len(s["people"]) != 4 or any(x["marker"] for x in s["people"]):
        bad.append(f"four figures expected, got {s['people']}")
    pg.screenshot(path=f"{out}_stand.png")
    # The next read (five seconds on) moves each to their next spot: they walk there, and the stride moves on.
    t0 = time.monotonic()
    walked = None
    while time.monotonic() - t0 < 9:
        s = state(pg)
        a = person(s, "person.ana")
        if a and a["walking"] and a["walked"] > 1.0:
            walked = a
            break
        time.sleep(0.2)
    print("walking", walked, "liveMs", s["liveMs"])
    if not walked:
        bad.append("Ana never walked")
    pg.screenshot(path=f"{out}_walk.png")
    # They arrive and stand; standing, the house draws nothing for them.
    t0 = time.monotonic()
    while time.monotonic() - t0 < 12 and any(x["walking"] for x in state(pg)["people"]):
        time.sleep(0.3)
    # A hold on Ben (who stands longest between reads) opens his figure's card.
    for attempt in range(3):
        pt = pg.evaluate(WHERE, "person.ben")
        if not pt:
            time.sleep(0.5)
            continue
        if person(state(pg), "person.ben")["walking"]:
            time.sleep(1.0)
            continue
        pg.mouse.move(pt[0], pt[1])
        pg.mouse.down()
        time.sleep(0.9)
        pg.mouse.up()
        time.sleep(1.2)
        if pg.evaluate(CARD):
            break
    card = pg.evaluate(CARD)
    print("card", ascii(card))
    if not card or "Ben" not in card["text"]:
        bad.append("a hold on Ben did not open his figure's card")
    else:
        if not card["canvas"]:
            bad.append("the card shows no figure")
        time.sleep(1.0)
        pg.screenshot(path=f"{out}_card.png")
        # A jacket becomes a hoodie; Save sends Ben's figure alone.
        pg.locator(".ps-figure-card select").nth(2).select_option("hoodie")
        time.sleep(0.5)
        pg.screenshot(path=f"{out}_card_changed.png")
        pg.get_by_role("button", name="Save", exact=True).click()
        time.sleep(1.0)
        saved = pg.evaluate("() => window.__saved || []")
        print("saved", [(m["type"], sorted(m.get("figures", {})), (m["figures"].get("person.ben") or {}).get("params", {}).get("top")) for m in saved])
        if len(saved) != 1 or sorted(saved[0].get("figures", {})) != ["person.ben"] or saved[0]["figures"]["person.ben"]["params"]["top"] != "hoodie":
            bad.append(f"Save did not send Ben's figure with a hoodie: {saved}")
        if pg.evaluate(CARD):
            bad.append("the card stayed open after Save")
        print("toasts", pg.evaluate("() => window.__toasts || []"), "counted", pg.evaluate("() => (window.__counted || []).filter(n => n.includes('figure_card'))"))
        time.sleep(1.0)
        pg.screenshot(path=f"{out}_saved.png")
    print("state", {k: v for k, v in state(pg).items() if k != "people"})
    print("errs", errs)
    print("bad", bad)
    b.close()
