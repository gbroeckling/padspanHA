# Deploying the held support posts page (support.php) to pad.traks.ca

Not run by any build or release: these steps are done by hand, after review. The page reads what the traks licence
server's step 13s writes (`web10/private/support-held.jsonl`); until 13s is live, or before its first held post, the
page says "none".

**Merge first.** `feat/pad-held-posts` goes to `main` (fast-forward) before anything is copied; deploy main's files.

**What changes on bcmail** (docroot `/var/www/clients/client1/web10/web/pad/`, private files in
`/var/www/clients/client1/web10/private/`):

| repo file | on bcmail | before |
|---|---|---|
| `server/pad_report/support.php` | `web/pad/support.php` | new |
| `server/pad_report/index.php` | `web/pad/index.php` | the "Held support posts" link in both views' top bar |

Nothing else changes: not pro.php, data.php, digest.php, pad.js, pad.css, the sign-in, the password or the session.
The fixture and the test stay in the repo.

## 1. Copy (from the dev PC, at main's commit)

```sh
md5sum server/pad_report/support.php server/pad_report/index.php       # note both
D=$(ssh padspan-colo mktemp -d)
scp server/pad_report/support.php server/pad_report/index.php "padspan-colo:$D/"
```

## 2. Install (on bcmail: `ssh padspan-colo`, with `D` set to the folder above)

A dated `.bak` of each changed file goes into `web10/private` first (never next to the page: the docroot is public).

```sh
T=$(date -u +%Y%m%dT%H%MZ)
P=/var/www/clients/client1/web10/web/pad
V=/var/www/clients/client1/web10/private
sudo cp -p "$P/index.php" "$V/pad_index.php.bak-$T"
[ -e "$P/support.php" ] && sudo cp -p "$P/support.php" "$V/pad_support.php.bak-$T"    # none on the first deploy
php -l "$D/support.php" && php -l "$D/index.php"
sudo install -m 644 -o www-data -g client1 "$D/support.php" "$P/support.php.new" && sudo mv -f "$P/support.php.new" "$P/support.php"
sudo install -m 644 -o www-data -g client1 "$D/index.php" "$P/index.php.new" && sudo mv -f "$P/index.php.new" "$P/index.php"
md5sum "$P/support.php" "$P/index.php"          # the same as on the dev PC
ls -l "$P/support.php" "$P/index.php"           # www-data client1, -rw-r--r--
rm -rf "$D"
echo "$T"                                       # the backups' stamp, for a rollback
```

## 3. Check signed out (403)

```sh
curl -s -o /dev/null -w '%{http_code}\n' https://pad.traks.ca/support.php            # 403
curl -s https://pad.traks.ca/support.php | grep -c 'Signed out'                       # 1 (the page's own 403, not the server's)
curl -sI https://pad.traks.ca/support.php | grep -i -E '^(cache-control|x-robots-tag):'   # no-store; noindex, nofollow
curl -s -o /dev/null -w '%{http_code}\n' https://pad.traks.ca/                        # 200 (the sign-in page)
```

## 4. Check signed in

On bcmail, the page run as www-data with a throwaway session (counts only, so no poster's words reach the terminal).
`$S` is www-data's own folder (mode 700), which your shell can't write or read: the page's output goes in through
`sudo -u www-data tee`, never a `>` redirect, and is read back with `sudo grep`.

```sh
S=$(sudo -u www-data mktemp -d)
printf 'pad_ok|i:1;' | sudo -u www-data tee "$S/sess_padcheck0000000000000000000000" >/dev/null   # printf: a newline breaks the session
sudo -u www-data php -d session.save_path="$S" -r 'session_id("padcheck0000000000000000000000"); include "/var/www/clients/client1/web10/web/pad/support.php";' | sudo -u www-data tee "$S/out.html" >/dev/null
sudo grep -c '<article class="post">' "$S/out.html"     # the held posts and unreadable lines; 0 with "none"
sudo grep -o '<p class="none">none</p>' "$S/out.html"   # only while nothing is held
sudo rm -rf "$S"
```

Then in a browser: https://pad.traks.ca/ → sign in with the pad password → **Held support posts** in the top bar (on
https://pad.traks.ca/ and on https://pad.traks.ca/?old=1) → the list, newest first, each post with a **Reply** link, or
"none".

## Rollback

```sh
P=/var/www/clients/client1/web10/web/pad; V=/var/www/clients/client1/web10/private; T=<the stamp from step 2>
sudo install -m 644 -o www-data -g client1 "$V/pad_index.php.bak-$T" "$P/index.php.new" && sudo mv -f "$P/index.php.new" "$P/index.php"
sudo rm -f "$P/support.php"     # or put back pad_support.php.bak-$T, if there was one
curl -s -o /dev/null -w '%{http_code}\n' https://pad.traks.ca/support.php            # 404
```

The held file is the licence server's and stays either way. Until the page is up, held posts can be read on bcmail
(read-only): `sudo wc -l /var/www/clients/client1/web10/private/support-held.jsonl`.
