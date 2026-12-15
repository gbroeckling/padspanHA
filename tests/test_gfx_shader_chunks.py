# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""Every three.js shader piece PadSpan replaces still exists in the vendored three.js.

Graphics review 2026-12-05, stage 0, test 4 (90-proposal.md section 5; audit 10, E15). It gates
the review's advice to stay on three.js r170 and upgrade only deliberately (appendix D), and every
later item that touches a patched material (items 5 and 7): PadSpan injects GLSL with
``sh.<stage>Shader.replace("#include <chunk>", ...)`` inside ``onBeforeCompile``, and a chunk that a
three.js release renames or moves makes that replace a silent no-op (the wall tops lose their night
glow, the painted walls their second colour, the Studio stage its floor, the glass its soft edge).

Held here, against vendor/three/three.module.min.js itself (tests/js/gfx_shader_chunks.mjs):
  * each patch's target is in its material's ShaderLib program (MeshBasic: basic, MeshStandard:
    standard, MeshLambert: lambert);
  * each three.js name its injected GLSL uses is declared before that target, in the program or in
    three's own prefix, and each #ifdef it tests is a define three.js sets;
  * every ``#include <name>`` in PadSpan's own GLSL (ShaderMaterials included) is a ShaderChunk;
  * PATCHES lists every patch: a new ``onBeforeCompile`` or ``replace("#include <`` in the panel
    code fails here until it is added, so nothing is patched unchecked.
Runs in CI (node is set up there).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_WWW = _ROOT / "custom_components" / "padspan_ha" / "www" / "padspan-ha"
_NODE = shutil.which("node")

# (id, file under views/, a line just before the patch, stage, target, the ShaderLib programs it runs in)
PATCHES = [
    ("glass-edge", "live_aboard.js", "function ghostMaterial(){", "fragment", "#include <color_fragment>", ["basic"]),
    ("walltop-lift", "live_aboard.js", "sh.uniforms.uTopGlow = topGlow;", "vertex", "#include <begin_vertex>", ["standard", "lambert"]),
    ("walls-two-colours", "live_aboard.js", "sh.uniforms.uTopGlow = topGlow;", "vertex", "#include <color_vertex>", ["standard", "lambert"]),
    ("walltop-glow", "live_aboard.js", "sh.uniforms.uTopGlow = topGlow;", "fragment", "#include <emissivemap_fragment>", ["standard", "lambert"]),
    ("floor-gloss", "live_aboard.js", "if (spec.gloss && profileOf().pbr) {", "vertex", "#include <begin_vertex>", ["standard"]),
    ("studio-stage-xz", "live_aboard_studio.js", "function padMat(){", "vertex", "#include <begin_vertex>", ["standard", "lambert"]),
    ("studio-stage-floor", "live_aboard_studio.js", "function padMat(){", "fragment", "#include <color_fragment>", ["standard", "lambert"]),
    ("studio-stage-glow", "live_aboard_studio.js", "function padMat(){", "fragment", "#include <emissivemap_fragment>", ["standard", "lambert"]),
]

_GLSL_WORDS = set("""
    float int bool uint void vec2 vec3 vec4 ivec2 ivec3 ivec4 bvec2 bvec3 bvec4 mat2 mat3 mat4 sampler2D
    if else for while return discard true false const in out inout uniform attribute varying precision
    highp mediump lowp ifdef ifndef endif define defined elif undef include
    abs sign floor ceil fract mod min max clamp mix step smoothstep length distance dot cross normalize
    sin cos tan asin acos atan pow exp log exp2 log2 sqrt inversesqrt fwidth dFdx dFdy texture texture2D
    reflect refract faceforward transpose inverse
""".split())


def _views(name: str) -> str:
    return (_WWW / "views" / name).read_text(encoding="utf-8")


def _js_string(src: str, i: int) -> tuple[str, int]:
    """The JS string literal (quoted or template, ${...} as 0.0) starting at src[i]. → (text, end)."""
    q = src[i]
    assert q in "\"'`", f"no string literal at {src[i:i + 40]!r}"
    out, j = [], i + 1
    while src[j] != q:
        if src[j] == "\\":
            out.append({"n": "\n", "t": "\t"}.get(src[j + 1], src[j + 1]))
            j += 2
        elif q == "`" and src.startswith("${", j):
            depth, j = 1, j + 2
            while depth:
                depth += {"{": 1, "}": -1}.get(src[j], 0)
                j += 1
            out.append("0.0")
        else:
            out.append(src[j])
            j += 1
    return "".join(out), j + 1


def _injected(src: str, start: int, target: str) -> str:
    """The second argument of the first .replace("<target>", ...) after `start`, constants resolved."""
    call = f'.replace("{target}",'
    i = src.index(call, start) + len(call)
    while src[i].isspace():
        i += 1
    text, i = _js_string(src, i)
    # "..." + NAME (a file-level template constant, as TWO_FACES_GLSL)
    while (m := re.match(r"\s*\+\s*([A-Z_][A-Z0-9_]*)", src[i:])):
        const = re.search(rf"const {m.group(1)} = ", src)
        assert const, f"{m.group(1)} is not a constant in this file"
        more, _ = _js_string(src, const.end())
        text += more
        i += m.end()
    return text


def _patch_list() -> dict:
    patches = []
    for pid, name, anchor, stage, target, libs in PATCHES:
        src = _views(name)
        assert src.count(anchor) == 1, f"{pid}: the line {anchor!r} is not once in {name}"
        start = src.index(anchor)
        body = src[start:src.index("customProgramCacheKey", start)]
        glsl = _injected(src, start, target)
        own = set(re.findall(r"\b(?:uniform|attribute|varying)\s+\w+\s+(\w+)\s*;", body))
        own |= set(re.findall(r"\b(?:float|int|bool|vec[234])\s+(\w+)\s*=", glsl))
        own |= set(re.findall(r"\b(?:float|vec[234])\s+(\w+)\s*;", body))
        macros = set(re.findall(r"#ifn?def\s+(\w+)", glsl))
        own |= set(re.findall(r"\b(\w+)\s*:", body[body.find("defines"):][:80])) if "defines" in body else set()
        code = re.sub(r"#\w+[^\n]*", " ", glsl)                 # preprocessor lines aside
        words = {w for w in re.findall(r"(?<![.\w])([A-Za-z_]\w*)", code)}
        uses = sorted(words - own - _GLSL_WORDS)
        for lib in libs:
            patches.append({"id": f"{pid}:{lib}", "lib": lib, "stage": stage, "target": target, "uses": uses,
                            "macros": sorted(macros - {"STAGE_GRID"})})   # STAGE_GRID: padMat's own define
    includes = set()
    for p in (_WWW / "views").glob("*.js"):
        includes |= set(re.findall(r"#include <(\w+)>", p.read_text(encoding="utf-8")))
    return {"includes": sorted(includes), "patches": patches}


def test_every_patch_site_is_listed():
    """A new onBeforeCompile or #include replace in the panel code joins PATCHES, so it is checked too."""
    per_file: dict[str, int] = {}
    for _pid, name, _anchor, _stage, _target, _libs in PATCHES:
        per_file[name] = per_file.get(name, 0) + 1
    found = {}
    for p in sorted(_WWW.rglob("*.js")):
        if "vendor" in p.parts or "lib" in p.relative_to(_WWW).parts[:1]:
            continue
        text = p.read_text(encoding="utf-8")
        n = len(re.findall(r"\.replace\(\s*[\"'`]#include <", text))
        if n or "onBeforeCompile" in text:
            found[p.name] = n
    assert found == per_file, f"patched shader pieces per file {found}, PATCHES lists {per_file}: add the new ones to PATCHES"
    onbc = {name: _views(name).count("onBeforeCompile") for name in per_file}
    assert onbc == {"live_aboard.js": 3, "live_aboard_studio.js": 1}, f"onBeforeCompile sites changed: {onbc}"


def test_the_injected_glsl_is_read():
    """The extraction itself: each patch's GLSL is found and names what it relies on."""
    by_id = {p["id"]: p for p in _patch_list()["patches"]}
    assert {"diffuseColor", "fwidth"} - set(by_id["glass-edge:basic"]["uses"]) == {"fwidth"}   # fwidth is GLSL's own
    assert {"vColor", "instanceColor", "normal", "position"} <= set(by_id["walls-two-colours:standard"]["uses"])
    assert by_id["walls-two-colours:lambert"]["macros"] == ["USE_COLOR", "USE_INSTANCING_COLOR"]
    assert "totalEmissiveRadiance" in by_id["walltop-glow:lambert"]["uses"]
    assert {"diffuseColor"} <= set(by_id["studio-stage-floor:standard"]["uses"])
    assert "vStage" not in by_id["studio-stage-floor:standard"]["uses"] and "aTop" not in by_id["walltop-lift:standard"]["uses"]


def test_every_replaced_piece_exists_in_the_vendored_three(tmp_path):
    if _NODE is None:
        pytest.skip("node is not installed")
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps(_patch_list()), encoding="utf-8")
    res = subprocess.run([_NODE, str(Path(__file__).parent / "js" / "gfx_shader_chunks.mjs"), str(_WWW), str(lst)],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in res.stdout.strip().splitlines() if ln.startswith("{")]
    assert lines, f"the harness itself failed:\n{res.stderr[-3000:]}"
    out = json.loads(lines[-1])
    assert out["checked"] >= len(PATCHES) * 2, out
    assert not out["failures"], f"three.js r{out['revision']}: " + json.dumps(out["failures"], indent=1)
