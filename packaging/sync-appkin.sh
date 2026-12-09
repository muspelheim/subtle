#!/usr/bin/env bash
# Refreshes the "by Appkin" block at the foot of the site's pages from appkin.dev: the markup
# between <!-- appkin:by --> and <!-- /appkin:by --> in every page that has them (landing/ and
# the licences page waiting in docs/site-licenses/), and its stylesheet, landing/assets/appkin-by.css.
# Both are taken as they are; only the --appkin-* colours in landing/assets/site.css adapt them.
# Run it when an app is added to Appkin or the block changes (docs/development.md, "Site"), then look at
# the pages and commit.
#
#   packaging/sync-appkin.sh
#
# APPKIN, https://appkin.dev by default, is where the block is taken from.
set -euo pipefail

cd "$(dirname "$0")/.."
APPKIN="${APPKIN:-https://appkin.dev}"
HTML="$APPKIN/embed/by-appkin/subtle.html"
CSS="$APPKIN/embed/by-appkin.css"
OPEN='<!-- appkin:by -->'
CLOSE='<!-- /appkin:by -->'

fail() {
  echo "sync-appkin.sh: $*" >&2
  exit 1
}

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Both files first: nothing changes unless both arrive.
curl -fsSL --proto-redir =https --max-time 30 -o "$work/block.html" "$HTML" || fail "$HTML did not download"
curl -fsSL --proto-redir =https --max-time 30 -o "$work/block.css" "$CSS" || fail "$CSS did not download"
grep -q 'class="appkin-by"' "$work/block.html" || fail "$HTML is not the block"
grep -q '\.appkin-by' "$work/block.css" || fail "$CSS is not the block's stylesheet"

mapfile -t pages < <(grep -rlF --include='*.html' -e "$OPEN" landing docs)
[[ ${#pages[@]} -gt 0 ]] || fail "no page has $OPEN"

# Every page is rewritten in the scratch folder first, so one with its markers out of order
# leaves them all as they were.
for i in "${!pages[@]}"; do
  awk -v first="$OPEN" -v last="$CLOSE" -v block="$work/block.html" '
    index($0, last) { if (!inside) exit 1; inside = 0; print; next }
    inside { next }
    { print }
    index($0, first) {
      while ((getline line < block) > 0) print line
      close(block)
      inside = 1
    }
    END { if (inside) exit 1 }
  ' "${pages[$i]}" >"$work/page-$i" || fail "${pages[$i]}: $OPEN and $CLOSE do not pair up"
done

for i in "${!pages[@]}"; do
  cat "$work/page-$i" >"${pages[$i]}"
  echo "${pages[$i]}"
done
cp "$work/block.css" landing/assets/appkin-by.css
echo landing/assets/appkin-by.css
