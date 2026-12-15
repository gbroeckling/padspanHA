"""The key reader page: irk-capture installed on a spare ESP32 from the browser.

site/guides/iphone-key-reader/ installs a ready-made irk-capture firmware with ESP Web Tools. The firmware is built by
scripts/build_key_reader.py from the public configs in firmware/<chip>.yaml, and firmware/manifest.json tells the
installer where each chip's image is. These three must agree, the configs must hold no secret and no Bluetooth but
irk-capture's own (it runs NimBLE itself), and the page must work before the images are committed: it shows "soon"
until every image the manifest names is there.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import re

import pytest
import yaml

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_PAGE = _ROOT / "site" / "guides" / "iphone-key-reader"
_FW = _PAGE / "firmware"
_SCRIPT = _ROOT / "scripts" / "build_key_reader.py"
_CHIPS = {"esp32": "ESP32", "esp32c3": "ESP32-C3", "esp32s3": "ESP32-S3", "esp32c6": "ESP32-C6"}
_REPO_RAW = "https://raw.githubusercontent.com/gbroeckling/padspanHA/main/"
_IRK_TAG = "v1.7.12"

pytestmark = pytest.mark.skipif(not (_PAGE.is_dir() and _SCRIPT.is_file()), reason="no key reader page in this tree")


def _script():
    spec = importlib.util.spec_from_file_location("build_key_reader", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _manifest() -> dict:
    return json.loads((_FW / "manifest.json").read_text(encoding="utf-8"))


def _pages() -> dict[str, str]:
    return {lang: (_PAGE / sub / "index.html").read_text(encoding="utf-8") for lang, sub in (("en", ""), ("de", "de"))}


def _code_lines(text: str) -> str:
    """The YAML without its comments."""
    return "\n".join(line.split("#", 1)[0] for line in text.splitlines())


# --------------------------------------------------------------------- manifest and build script


def test_the_manifest_names_the_four_chips_where_the_build_script_puts_them() -> None:
    m = _manifest()
    assert m["version"] == _IRK_TAG[1:] and m["new_install_prompt_erase"] is True and m["name"]
    assert [b["chipFamily"] for b in m["builds"]] == list(_CHIPS.values())
    mod = _script()
    assert set(mod.CHIPS) == set(_CHIPS)
    for chip, family in _CHIPS.items():
        build = next(b for b in m["builds"] if b["chipFamily"] == family)
        assert build["parts"] == [{"path": f"{chip}/firmware.factory.bin", "offset": 0}], chip
        assert mod.output_path(chip) == _FW / build["parts"][0]["path"], chip


def test_the_build_script_imports_and_explains_itself(capsys) -> None:
    mod = _script()
    with pytest.raises(SystemExit) as e:
        mod.main(["--help"])
    assert e.value.code == 0
    assert "2026.11.2" in capsys.readouterr().out


def test_the_build_script_refuses_any_other_esphome(monkeypatch) -> None:
    mod = _script()
    built: list[str] = []
    monkeypatch.setattr(mod, "build", lambda chip: built.append(chip))
    for found in ("2026.7.2", "2026.11.3", ""):
        monkeypatch.setattr(mod, "esphome_version", lambda found=found: found)
        with pytest.raises(SystemExit, match="ESPHome 2026.11.2 is needed"):
            mod.main([])
    assert built == []
    monkeypatch.setattr(mod, "esphome_version", lambda: "2026.11.2")
    mod.main(["--chip", "esp32c3"])
    assert built == ["esp32c3"]


def test_the_build_script_refuses_an_image_for_another_chip() -> None:
    mod = _script()

    def image(start: int, chip_id: int) -> bytes:
        head = bytes([0xE9, 3, 2, 0x20]) + bytes(8) + chip_id.to_bytes(2, "little") + bytes(2)
        return b"\xff" * start + head + bytes(64)

    assert mod.image_problem("esp32", image(0x1000, 0)) is None
    assert mod.image_problem("esp32c3", image(0, 5)) is None
    assert mod.image_problem("esp32s3", image(0, 9)) is None
    assert mod.image_problem("esp32c6", image(0, 13)) is None
    assert "not esp32c6" in mod.image_problem("esp32c6", image(0, 5))
    assert "no ESP image" in mod.image_problem("esp32", image(0, 0))
    assert "no ESP image" in mod.image_problem("esp32c3", b"")


def test_git_keeps_the_firmware_images() -> None:
    """The images are committed after the build: .gitignore must not drop them, and .gitattributes keeps them binary."""
    import subprocess

    paths = [f"site/guides/iphone-key-reader/firmware/{chip}/firmware.factory.bin" for chip in _CHIPS]
    try:
        ignored = subprocess.run(["git", "check-ignore", *paths], cwd=_ROOT, capture_output=True, text=True)
        attrs = subprocess.run(["git", "check-attr", "binary", *paths], cwd=_ROOT, capture_output=True, text=True)
    except OSError:
        pytest.skip("no git")
    if ignored.returncode not in (0, 1) or attrs.returncode != 0:
        pytest.skip("not a git checkout")
    assert ignored.stdout.strip() == ""
    assert attrs.stdout.count("binary: set") == len(paths)


# --------------------------------------------------------------------- the public configs


@pytest.mark.parametrize("chip", sorted(_CHIPS))
def test_each_config_holds_no_secret_and_no_other_bluetooth(chip: str) -> None:
    text = (_FW / f"{chip}.yaml").read_text(encoding="utf-8")
    code = _code_lines(text)
    cfg = yaml.safe_load(text)
    for word in ("password", "encryption", "key:", "!secret", "esp32_ble", "esp32_improv", "bluetooth_proxy",
                 "esp32_ble_tracker", "ble_client"):
        assert word not in code, (chip, word)
    assert cfg["api"] is None                      # no key: Home Assistant adds it as it is, adopting gives it one
    assert cfg["ota"] == [{"platform": "esphome"}]
    assert cfg["wifi"] == {"ap": {"ssid": "IRK Capture Setup"}}     # no ssid or password of anyone's network
    assert "improv_serial" in cfg and "captive_portal" in cfg
    assert not re.search(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+", text)


@pytest.mark.parametrize("chip", sorted(_CHIPS))
def test_each_config_is_irk_capture_pinned_to_its_tag(chip: str) -> None:
    text = (_FW / f"{chip}.yaml").read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    assert cfg["esphome"]["min_version"] == "2026.9.0"
    assert cfg["esphome"]["name_add_mac_suffix"] is True and cfg["esphome"]["project"]["version"] == _IRK_TAG[1:]
    assert cfg["esp32"] == {"variant": chip, "framework": {"type": "esp-idf"}}
    # Both refs: the package file, and the component the package pulls with ${irk_component_ref}.
    assert cfg["substitutions"]["irk_component_ref"] == _IRK_TAG
    assert cfg["packages"] == {"irk_capture": {"url": "https://github.com/DerekSeaman/irk-capture", "ref": _IRK_TAG,
                                               "file": "ESPHome Devices/irk-capture-base.yaml"}}
    url = cfg["dashboard_import"]["package_import_url"]
    assert url == f"github://gbroeckling/padspanHA/{(_FW / f'{chip}.yaml').relative_to(_ROOT).as_posix()}@main"
    assert "Derek Seaman" in text and "MIT" in text and "LICENSE-irk-capture.txt" in text


def test_the_four_configs_differ_only_in_their_chip() -> None:
    base = (_FW / "esp32.yaml").read_text(encoding="utf-8")
    for chip in _CHIPS:
        text = (_FW / f"{chip}.yaml").read_text(encoding="utf-8")
        assert text.replace(f"variant: {chip}\n", "variant: esp32\n").replace(f"/{chip}.yaml@", "/esp32.yaml@") == base


def test_the_mit_notice_ships_whole_beside_the_configs_and_on_both_pages() -> None:
    notice = (_FW / "LICENSE-irk-capture.txt").read_text(encoding="utf-8").strip()
    assert notice.startswith("MIT License\n\nCopyright (c) 2026 Derek Seaman\n\nPermission is hereby granted")
    assert notice.endswith("OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.")
    for lang, html in _pages().items():
        shown = re.search(r'<pre class="lic">(.*?)</pre>', html, re.S)
        assert shown and shown.group(1).strip() == notice, lang


# --------------------------------------------------------------------- the page


def test_both_pages_install_from_the_manifest_and_credit_irk_capture() -> None:
    manifest_url = _REPO_RAW + (_FW / "manifest.json").relative_to(_ROOT).as_posix()
    scripts = set()
    for lang, html in _pages().items():
        assert html.count("<esp-web-install-button") == 1, lang
        assert f'<esp-web-install-button manifest="{manifest_url}">' in html, lang
        assert '<button slot="activate"' in html and '<span slot="unsupported">' in html, lang
        assert 'href="https://github.com/DerekSeaman/irk-capture"' in html and "Derek Seaman" in html, lang
        assert "MIT" in html, lang
        for chip in _CHIPS:      # the public config of every chip, and it is there
            link = f"https://github.com/gbroeckling/padspanHA/blob/main/site/guides/iphone-key-reader/firmware/{chip}.yaml"
            assert f'href="{link}"' in html, (lang, chip)
        scripts.add(re.search(r"<script>(.*?)</script>", html, re.S).group(1))
    assert len(scripts) == 1, "the two pages run the same script"


def test_the_page_shows_soon_until_every_image_is_there() -> None:
    """Before the images are committed the installer would fail, so the page starts with its "soon" line and the
    installer hidden; the script shows the installer, and only then loads ESP Web Tools, once every image the manifest
    names answers."""
    for lang, html in _pages().items():
        assert re.search(r'<p id="kr-soon">[^<]{10,}</p>', html), lang
        assert '<div id="kr-ready" hidden>' in html, lang
        script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
        assert "m.builds.map" in script and 'method: "HEAD"' in script, lang
        assert script.index("Promise.all") < script.index("esp-web-tools@"), lang
        assert re.search(r"https://unpkg\.com/esp-web-tools@\d+\.\d+\.\d+/dist/web/install-button\.js", script), lang
        assert "<script " not in html, "ESP Web Tools loads only once the firmware is there"


def test_the_german_page_is_the_english_one_in_german() -> None:
    pages = _pages()
    assert '<html lang="de">' in pages["de"]
    ids = {lang: re.findall(r'\sid="([^"]+)"', html) for lang, html in pages.items()}
    assert ids["en"] == ids["de"]
    assert pages["de"].count("<h2>") == pages["en"].count("<h2>")
    assert pages["de"].count("<li>") == pages["en"].count("<li>")
    assert '<a href="/guides/iphone-key-reader/" hreflang="en" lang="en">English</a>' in pages["de"]
    assert '<a href="/guides/iphone-key-reader/de/" hreflang="de" lang="de">Deutsch</a>' in pages["en"]
    guides = (_ROOT / "site" / "guides" / "index.html").read_text(encoding="utf-8")
    assert 'href="/guides/iphone-key-reader/"' in guides and 'href="/guides/iphone-key-reader/de/"' in guides
