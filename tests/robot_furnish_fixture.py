"""A made-up house as a robot vacuum maps it, for tests/test_robot_furnish.py (never a real robot's map).

12 m × 8 m, 5 cm cells, half a metre of unknown round it. PadSpan's rooms: Bedroom (0,0)-(5,4), Living Room
(5,0)-(12,4), Kitchen (5,4)-(12,8) and an outdoor Upper Deck (0,4)-(5,8). What the robot met:

  bed          an enclosed block against the bedroom's top wall, 1.6 × 2.1, foot towards +y
  nightstand   a small enclosed block beside the bed's head, 0.45 × 0.45
  L sofa       an enclosed L in the living room: a 3.0 m run 0.9 deep, its return 0.9 wide at its -x end, 2.3 deep
  table        a table's and its chairs' legs (single wall specks) round (10, 1.5)
  counter      a counter run against the kitchen's +y wall, 4.5 × 0.6: its front drawn, the wall behind never seen
  island       a 3.2 × 1.5 block in the kitchen with stool legs at its +x end
  planter      an enclosed block on the outdoor deck (never offered: an outdoor room)
  ghost        a 0.5 × 0.5 enclosed block in the living room, in render "a" only (a bag left out one day)
"""

from __future__ import annotations

CELL = 0.05
PAD = 0.5
W, H = int((12 + 2 * PAD) / CELL), int((8 + 2 * PAD) / CELL)
TO_WORLD = [CELL, 0.0, -PAD, 0.0, CELL, -PAD]          # cell units (a corner) → metres
UNK, FLOOR, WALL = 0, 1, 2

ROOMS = [
    {"name": "Bedroom", "pts": [[0, 0], [5, 0], [5, 4], [0, 4]], "indoor": True},
    {"name": "Living Room", "pts": [[5, 0], [12, 0], [12, 4], [5, 4]], "indoor": True},
    {"name": "Kitchen", "pts": [[5, 4], [12, 4], [12, 8], [5, 8]], "indoor": True},
    {"name": "Upper Deck", "pts": [[0, 4], [5, 4], [5, 8], [0, 8]], "indoor": False},
]


def _ij(x: float, y: float) -> tuple[int, int]:
    return int(round((x + PAD) / CELL)), int(round((y + PAD) / CELL))


class _G:
    def __init__(self) -> None:
        self.cells = bytearray(W * H)

    def fill(self, x0, y0, x1, y1, v) -> None:
        (i0, j0), (i1, j1) = _ij(x0, y0), _ij(x1, y1)
        for j in range(j0, j1):
            for i in range(i0, i1):
                self.cells[j * W + i] = v

    def hline(self, x0, x1, y) -> None:
        self.fill(x0, y, x1, y + CELL, WALL)

    def vline(self, x, y0, y1) -> None:
        self.fill(x, y0, x + CELL, y1, WALL)

    def block(self, x0, y0, x1, y1) -> None:
        """Something the robot drove round: its outline drawn as wall, unknown inside."""
        self.fill(x0, y0, x1, y1, UNK)
        self.hline(x0, x1, y0)
        self.hline(x0, x1, y1 - CELL)
        self.vline(x0, y0, y1)
        self.vline(x1 - CELL, y0, y1)

    def speck(self, x, y) -> None:
        self.fill(x, y, x + CELL, y + CELL, WALL)


def render(which: str = "a") -> dict:
    """One render: {w, h, cells, cell_px: 1}. "a" has the ghost, "b" not."""
    g = _G()
    g.fill(0, 0, 12, 8, FLOOR)
    # The house's walls (the +y wall behind the counter run is never seen: the counter's front is drawn instead).
    g.hline(0, 12, 0)
    g.vline(0, 0, 8)
    g.vline(12 - CELL, 0, 8)
    g.hline(0, 6.0, 8 - CELL)
    g.hline(10.5, 12, 8 - CELL)
    # Bedroom | living, with a door; living | kitchen, open between 7 and 10; bedroom | deck, a door at 1..2.
    g.vline(5, 0, 1.5)
    g.vline(5, 2.5, 8)
    g.hline(5, 7, 4)
    g.hline(10, 12, 4)
    g.hline(0, 1, 4)
    g.hline(2, 5, 4)
    # Furniture.
    g.block(1.5, 0.0, 3.1, 2.1)                  # bed, head on the wall
    g.block(0.9, 0.05, 1.35, 0.5)                # nightstand
    g.block(6.0, 2.6, 9.0, 3.5)                  # sofa's run
    g.block(6.0, 1.2, 6.9, 3.5)                  # its return
    g.fill(6.05, 2.65, 8.95, 3.45, UNK)
    g.fill(6.05, 1.25, 6.85, 3.45, UNK)
    for x, y in ((9.2, 1.05), (10.8, 1.05), (9.2, 1.95), (10.8, 1.95), (9.6, 0.6), (10.0, 0.6), (10.4, 0.6),
                 (9.6, 2.4), (10.0, 2.4), (10.4, 2.4)):
        g.speck(x, y)                            # table and chairs
    g.fill(6.0, 7.4, 10.5, 8.0, UNK)             # counter run: never reached...
    g.hline(6.0, 10.5, 7.4)                      # ...its front drawn
    g.fill(6.0, 7.95, 10.5, 8.0, UNK)
    g.block(6.5, 5.0, 9.7, 6.5)                  # island
    for x, y in ((10.1, 5.2), (10.1, 5.7), (10.1, 6.2), (10.4, 5.45)):
        g.speck(x, y)                            # its stools
    g.block(2.1, 5.6, 2.9, 6.4)                  # a planter on the deck
    if which == "a":
        g.block(10.8, 3.0, 11.3, 3.5)            # the ghost
    return {"w": W, "h": H, "cells": g.cells, "cell_px": 1}


def png(which: str = "a", px: int = 4) -> tuple[bytes, float]:
    """The render as a map camera draws it (transparent round the house, the floor blue, the walls grey), px pixels a
    cell: (PNG bytes, metres a pixel)."""
    import io

    from PIL import Image
    r = render(which)
    colours = {UNK: (0, 0, 0, 0), FLOOR: (160, 196, 250, 255), WALL: (110, 110, 110, 255)}
    im = Image.new("RGBA", (W, H))
    im.putdata([colours[c] for c in r["cells"]])
    im = im.resize((W * px, H * px), Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue(), CELL / px
