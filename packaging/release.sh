#!/bin/sh
# Publish a new version: packaging/release.sh 1.2.0
# Tests, tags and pushes the code, then points the formula at it. Homebrew users, and Origo itself, get it from there.
set -eu
cd "$(dirname "$0")/.."
[ "$#" -eq 1 ] || { echo "Usage: packaging/release.sh 1.2.0" >&2; exit 1; }
version=$1
[ "$(git branch --show-current)" = main ] || { echo "Switch to main first." >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Commit your changes first." >&2; exit 1; }
.venv/bin/python packaging/check_release.py --release="$version"
repo=https://github.com/owenlol12/origo
command -v gh >/dev/null || { echo "Install the GitHub CLI first." >&2; exit 1; }
notes=$(awk -v v="## [$version] - " 'index($0, v) == 1 {on=1; next} /^## / || /^\[.*\]: / {on=0} on' CHANGELOG.md)
[ -n "$notes" ] || { echo "Add release notes to CHANGELOG.md first." >&2; exit 1; }

node --test tests/test_ui.cjs
.venv/bin/python -m unittest discover tests
sed -i '' "s/^__version__ = .*/__version__ = \"$version\"/" origo/__init__.py
git commit -m "chore(release): set version to $version" -- origo/__init__.py
git tag -a "v$version" -m "Origo $version"
git push --atomic origin main "refs/tags/v$version"

archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl -fsSL --retry 3 -o "$archive" "$repo/archive/refs/tags/v$version.tar.gz"
[ -s "$archive" ] || { echo "The release archive is empty." >&2; exit 1; }
gzip -t "$archive"
tar -tzf "$archive" >/dev/null
sha=$(shasum -a 256 "$archive")
sha=${sha%% *}
sed -i '' -e "s|^  url \".*\"|  url \"$repo/archive/refs/tags/v$version.tar.gz\"|" -e "s|^  sha256 \".*\"|  sha256 \"$sha\"|" Formula/origo.rb
git commit -m "build(formula): point to $version" -- Formula/origo.rb
git push origin main
printf '%s\n' "$notes" | gh release create "v$version" --verify-tag --title "Origo $version" --notes-file -
