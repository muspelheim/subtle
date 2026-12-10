#!/usr/bin/env bash
# Puts one released version of Subtle on GitHub: the tag v<VERSION> on the commit it was built
# from, pushed, and a GitHub release with the signed installer, its signature and SHA256SUMS.
#
#   packaging/github-release.sh VERSION
#
# release.sh runs it after publishing to updates.subtle.appkin.dev; run it by hand for a version
# built with --no-publish and published later. The installer and its .sig come from
# build/release/VERSION, as release.sh left them; the commit from the tag, if there is one, or
# else from build/release/VERSION/commit, which release.sh writes. Settings › About › Source code
# opens the tag, so it must be the very commit the installer was built from.
set -euo pipefail

cd "$(dirname "$0")/.."

fail() {
  echo "github-release.sh: $*" >&2
  exit 1
}

version="${1:-}"
[[ $# -eq 1 && "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "usage: github-release.sh VERSION"
tag="v$version"
out="build/release/$version"
setup="$out/Subtle_${version}_x64-setup.exe"
[[ -f "$setup" && -f "$setup.sig" ]] || fail "no signed installer in $out: build it with release.sh"

if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
  commit="$(git rev-parse "$tag^{commit}")"
else
  [[ -s "$out/commit" ]] || fail "no tag $tag, and no $out/commit to say what $version was built from"
  commit="$(cat "$out/commit")"
fi
built="$(git show "$commit:app/tauri.conf.json" | python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])')"
[[ "$built" == "$version" ]] || fail "$commit is version $built, not $version"
git rev-parse -q --verify "refs/tags/$tag" >/dev/null || git tag -a "$tag" -m "Subtle $version" "$commit"
git push --quiet origin "refs/tags/$tag"

gh release view "$tag" >/dev/null 2>&1 && fail "GitHub already has the release $tag"

(cd "$out" && sha256sum "$(basename "$setup")" >SHA256SUMS)
previous="$(git describe --tags --abbrev=0 "$tag^" 2>/dev/null || true)"
if [[ -n "$previous" ]]; then
  changes="$(git log --reverse --format='- %s' "$previous..$tag")"
else
  changes="- The first release on GitHub."
fi
notes="$(cat <<EOF
**Download [Subtle_${version}_x64-setup.exe](https://github.com/muspelheim/subtle/releases/download/$tag/Subtle_${version}_x64-setup.exe)** for Windows 10 or 11, 64-bit. The installer is not code-signed yet: if SmartScreen stops it, click More info, then Run anyway. Subtle already installed updates itself to this version.

The \`.sig\` is the updater's signature of the installer, by the key in \`app/updater.pub\`; \`SHA256SUMS\` holds its SHA-256. The source of this version is this tag.

## Changes

$changes
EOF
)"
gh release create "$tag" "$setup" "$setup.sig" "$out/SHA256SUMS" \
  --verify-tag --latest --title "Subtle $version" --notes "$notes"
