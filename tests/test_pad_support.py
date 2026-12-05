# PadSpan HA — BLE Room-Presence Tracking for Home Assistant
# Copyright (C) 2026 Garry Broeckling
# Licensed under the GNU General Public License v3.0
"""pad.traks.ca's held support posts (server/pad_report/support.php): the support-form posts the traks licence server
kept past its caps (step 13s), in private/support-held.jsonl. Run through PHP's own server where PHP is installed (CI;
skipped on the developer's PC): signed out 403; every value text only (a post holding <script> and CR/LF too); Reply a
mailto: link only; "none" for an empty or missing file; "unreadable line" for a bad line; the licence repo's shared
fixture read as written. Without PHP the fixture's hash and the page's own source are still checked."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRV = ROOT / "server" / "pad_report"
if not (SRV / "support.php").exists():
    pytest.skip("no server/ in this tree (the Bright derivation carries none)", allow_module_level=True)
SRC = (SRV / "support.php").read_text(encoding="utf-8")
FIXTURE = ROOT / "tests" / "fixtures" / "support_held_fixture.jsonl"
# The held-post format is shared with the licence server and locked in: this fixture is a copy of
# traks-license-server's tests/support_held_fixture.jsonl, whose test (test_licence.py) holds the same sha256 and
# checks the server writes exactly these lines. Neither copy changes alone.
FIXTURE_SHA256 = "832c018ed85b94059125fe42e3f38d7bb9331157449532a751d95c8b34b15e9c"
PHP = shutil.which("php")
SHOWN = ["at", "product", "name", "email", "licence", "subject"]


def _fixture_bytes() -> bytes:
    return FIXTURE.read_bytes().replace(b"\r\n", b"\n")      # a Windows checkout may have made it CRLF


def _fixture_posts() -> list[dict]:
    return [json.loads(x) for x in _fixture_bytes().decode("utf-8").split("\n") if x]


def _esc(v: str) -> str:
    """htmlspecialchars($v, ENT_QUOTES)."""
    return (v.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
            .replace("'", "&#039;"))


# ── Without PHP ──────────────────────────────────────────────────────────────

def test_the_fixture_is_the_licence_servers():
    assert hashlib.sha256(_fixture_bytes()).hexdigest() == FIXTURE_SHA256
    for p in _fixture_posts():
        assert list(p) == ["v", *SHOWN, "message"] and p["v"] == 1, p


def test_every_value_goes_out_through_h_and_there_is_no_script():
    echoes = re.findall(r"<\?=\s*(.*?)\s*\?>", SRC)
    assert echoes and all(e.startswith("h(") for e in echoes), [e for e in echoes if not e.startswith("h(")]
    assert "<script" not in SRC.lower() and "echo $" not in SRC and "print" not in SRC
    assert "header('Cache-Control: no-store');" in SRC and "header('X-Robots-Tag: noindex, nofollow');" in SRC
    assert "default-src 'none'" in SRC and "script-src" not in SRC, "the CSP allows no script"
    # The session check comes before anything is read.
    assert SRC.index("empty($_SESSION['pad_ok'])") < SRC.index("support-held.jsonl';")


def test_the_deploy_docs_signed_in_check_writes_as_www_data():
    """DEPLOY_support.md, step 4 (the review): $S is made by www-data with mode 0700, so a `> "$S/…"` redirect, which
    the administrator's own shell does, can't write there ("Permission denied": php never runs, both greps fail). The
    page's output goes through a pipe into `sudo -u www-data tee`, and is read back with sudo."""
    step = (SRV / "DEPLOY_support.md").read_text(encoding="utf-8").split("## 4. Check signed in", 1)[1].split("\n## ", 1)[0]
    lines = [ln.split("  #", 1)[0].rstrip() for ln in re.search(r"```sh\n(.*?)```", step, re.S).group(1).splitlines()]
    assert "S=$(sudo -u www-data mktemp -d)" in lines
    assert not [ln for ln in lines if re.search(r'>>?\s*"?\$S/', ln)], "nothing is redirected into $S by the shell itself"
    (php,) = [ln for ln in lines if "php -d session.save_path=" in ln]
    assert php.startswith("sudo -u www-data php ") and php.endswith('| sudo -u www-data tee "$S/out.html" >/dev/null')
    reads = [ln for ln in lines if '"$S/out.html"' in ln and " tee " not in ln]
    assert len(reads) == 2 and all(ln.startswith("sudo grep ") for ln in reads), reads
    assert lines[-1] == 'sudo rm -rf "$S"'


def test_the_main_page_links_it_in_both_views():
    page = (SRV / "index.php").read_text(encoding="utf-8")
    assert page.count('<a href="support.php">Held support posts</a>') == 2
    assert '<div class="top"><a href="support.php">Held support posts</a>' in page
    assert '<div class="pad-top"><a href="support.php">Held support posts</a>' in page


# ── Through PHP ──────────────────────────────────────────────────────────────

class Site:
    def __init__(self, root: Path, port: int, sid: str):
        self.root, self.port, self.sid = root, port, sid
        self.held = root / "private" / "support-held.jsonl"

    def get(self, signed_in: bool = True, sid: str | None = None):
        """(code, headers, text) of /support.php."""
        hd = {"Cookie": f"padspan_report={sid or self.sid}"} if signed_in or sid else {}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/support.php", headers=hd)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.headers, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode("utf-8")

    def put(self, data: bytes | None) -> None:
        """The held file as these bytes; None: no file."""
        if self.held.exists():
            os.chmod(self.held, 0o640)
            self.held.unlink()
        if data is not None:
            self.held.write_bytes(data)


@pytest.fixture
def site(request, tmp_path):
    """support.php under PHP's own server on 127.0.0.1, its private/ two folders up as on bcmail, one signed-in session."""
    if not PHP:
        pytest.skip("php is not installed")
    try:                                     # where pytest-socket blocks sockets (Home Assistant's test plugin): this one may
        request.getfixturevalue("socket_enabled")
    except pytest.FixtureLookupError:
        pass
    root = tmp_path
    pad = root / "web" / "pad"
    pad.mkdir(parents=True)
    (root / "private").mkdir()
    (root / "sessions").mkdir()
    shutil.copy(SRV / "support.php", pad / "support.php")       # its private/ is two up, as on bcmail (web10/web/pad)
    lint = subprocess.run([PHP, "-l", str(pad / "support.php")], capture_output=True, text=True, timeout=60)
    assert lint.returncode == 0, lint.stdout + lint.stderr
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    errors = root / "php-errors.log"
    proc = subprocess.Popen([PHP, "-d", f"session.save_path={root / 'sessions'}", "-d", "display_errors=0", "-d", "log_errors=1",
                             "-d", f"error_log={errors}", "-d", "error_reporting=-1", "-S", f"127.0.0.1:{port}", "-t", str(pad)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sid = "padsupporttest0123456789abcdefgh"
    (root / "sessions" / f"sess_{sid}").write_text("pad_ok|i:1;", encoding="utf-8")   # signed in, as index.php leaves it
    s = Site(root, port, sid)
    for _ in range(100):
        try:
            s.get(signed_in=False)
            break
        except OSError:
            time.sleep(0.05)
    try:
        yield s
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    assert not errors.exists() or errors.read_text(encoding="utf-8").strip() == "", errors.read_text(encoding="utf-8")


def _posts(text: str) -> list[str]:
    return re.findall(r'<article class="post">(.*?)</article>', text, re.S)


def test_signed_out_is_403_and_shows_nothing(site):
    site.put(_fixture_bytes())
    for code, h, text in (site.get(signed_in=False), site.get(sid="nosuchsession0123456789abcdefghij")):
        assert code == 403 and h.get("Cache-Control") == "no-store" and "noindex" in h.get("X-Robots-Tag", "")
        assert "ann@example.com" not in text and "Held support posts" in text and "<article" not in text


def test_the_fixture_shows_newest_first_as_text(site):
    site.put(_fixture_bytes())
    code, h, text = site.get()
    assert code == 200 and h.get("Cache-Control") == "no-store" and "noindex" in h.get("X-Robots-Tag", "")
    assert "script-src" not in h.get("Content-Security-Policy", "") and "default-src 'none'" in h.get("Content-Security-Policy", "")
    posts, want = _posts(text), list(reversed(_fixture_posts()))
    assert len(posts) == 5 and "5 held posts" in text
    for got, p in zip(posts, want):
        for k in SHOWN:
            assert f"<dd>{_esc(p[k]) if p[k] else '–'}</dd>" in got, (k, p[k])
        assert f'<pre class="msg">{_esc(p["message"])}</pre>' in got
    assert "<script" not in text and "<img" not in text and "<b>" not in text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in text and "&lt;img src=x onerror=alert(1)&gt;" in text


def test_a_post_holding_script_and_cr_lf_shows_as_text(site):
    post = {"v": 1, "at": "2026-12-05T11:00:00Z", "product": "traks", "name": "a\r\nb<script>alert(1)</script>",
            "email": "c@example.com", "licence": "</dd><script>x</script>", "subject": "s\r\nBcc: e@example.net\"'",
            "message": "<script>alert(\"m\")</script>\r\nline 2 </pre><iframe src=x>"}
    site.put((json.dumps(post) + "\n").encode())
    code, _, text = site.get()
    (got,) = _posts(text)
    assert code == 200 and "<script" not in text and "<iframe" not in text and text.count("</pre>") == 1
    assert "<dd>a\r\nb&lt;script&gt;alert(1)&lt;/script&gt;</dd>" in got and "<dd>&lt;/dd&gt;&lt;script&gt;x&lt;/script&gt;</dd>" in got
    assert "<dd>s\r\nBcc: e@example.net&quot;&#039;</dd>" in got
    assert '<pre class="msg">&lt;script&gt;alert(&quot;m&quot;)&lt;/script&gt;\r\nline 2 &lt;/pre&gt;&lt;iframe src=x&gt;</pre>' in got


def test_reply_is_a_mailto_link_only(site):
    site.put(_fixture_bytes())
    code, _, text = site.get()
    replies = re.findall(r'<a class="reply" href="([^"]*)">Reply</a>', text)
    assert len(replies) == 5 and all(r.startswith("mailto:") for r in replies)
    assert set(re.findall(r'href="([^"]*)"', text)) - set(replies) == {"/", "/?logout=1", "favicon.png"}
    assert "mailto:ann@example.com?subject=Re%3A%20Install%20question" in replies
    assert "mailto:eve%2Btag@example.com?subject=Re%3A%20%26lt%3Bimg%20src%3Dx%20onerror%3Dalert%281%29%26gt%3B%20Bcc%3A%20x%40example.net" not in replies
    eve = [r for r in replies if r.startswith("mailto:eve%2Btag@example.com?subject=")]
    assert eve == ["mailto:eve%2Btag@example.com?subject=Re%3A%20%3Cimg%20src%3Dx%20onerror%3Dalert%281%29%3E%20Bcc%3A%20x%40example.net"]
    assert "mailto:x@example.com?subject=Re%3A%20Support%20request" in replies
    # An address that isn't plain gets no link at all: never javascript:, never a second recipient or header.
    odd = ["javascript:alert(1)//@example.com", "a@example.com?cc=b@example.net", '"x y"@example.com', "a@example.com\r\nBcc: b@x.net", ""]
    site.put("".join(json.dumps({"v": 1, "at": "2026-12-05T12:00:00Z", "email": e, "subject": "q", "message": "m"}) + "\n"
                     for e in odd).encode())
    code, _, text = site.get()
    assert code == 200 and len(_posts(text)) == 5 and 'class="reply"' not in text and text.count("No reply address") == 5
    assert "javascript:" not in text.replace("<dd>javascript:alert(1)//@example.com</dd>", "")


@pytest.mark.parametrize("data", [None, b"", b"\n\n  \n"], ids=["missing", "empty", "blank lines"])
def test_an_empty_or_missing_file_shows_none(site, data):
    site.put(data)
    code, _, text = site.get()
    assert code == 200 and '<p class="none">none</p>' in text and "<article" not in text


def test_an_unparseable_line_shows_unreadable_line(site):
    lines = _fixture_bytes().decode("utf-8").split("\n")[:-1]
    extra = json.dumps({"v": 1, "at": "2026-12-05T13:00:00Z", "product": "traks", "name": "With more", "email": "m@example.com",
                        "licence": "", "subject": "more", "message": "kept", "ip": "203.0.113.9", "v2": {"x": 1}})
    data = "\n".join([lines[0], "not json {", '["a", "list"]', "42", '"a string"', lines[1], extra]) + "\n"
    site.put(data.encode())
    code, _, text = site.get()
    posts = _posts(text)
    assert code == 200 and len(posts) == 7 and "3 held posts, 4 unreadable lines" in text
    assert [p.strip() for p in posts[2:6]] == [f'<p class="bad">Line {n}: unreadable line</p>' for n in (5, 4, 3, 2)]
    assert "With more" in posts[0] and "203.0.113.9" not in text, "fields it doesn't know are ignored"
    assert "ann@example.com" in posts[6] and "eve+tag@example.com" in posts[1]


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs POSIX modes, not root")
def test_a_file_it_cannot_read_says_so(site):
    site.put(_fixture_bytes())
    os.chmod(site.held, 0)
    try:
        code, _, text = site.get()
        assert code == 200 and "The held file is there but can't be read." in text and "<article" not in text
    finally:
        os.chmod(site.held, 0o640)
