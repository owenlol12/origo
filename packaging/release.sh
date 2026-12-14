#!/bin/sh
# Publish a new version: packaging/release.sh 1.2.0
# Tests, tags and pushes the code, then points the formula at it. Homebrew users, and Origo itself, get it from there.
set -e
cd "$(dirname "$0")/.."
version=$1
echo "$version" | grep -qE '^[0-9]+\.[0-9]+\.[0-9]+$' || { echo "Usage: packaging/release.sh 1.2.0" >&2; exit 1; }
[ "$(git branch --show-current)" = main ] || { echo "Switch to main first." >&2; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "Commit your changes first." >&2; exit 1; }
grep -qE "^## \[$version\] - [0-9]{4}-[0-9]{2}-[0-9]{2}$" CHANGELOG.md || { echo "Add a \"## [$version] - $(date +%F)\" section to CHANGELOG.md first." >&2; exit 1; }
repo=https://github.com/owenlol12/origo

.venv/bin/python -m unittest discover tests
sed -i '' "s/^__version__ = .*/__version__ = \"$version\"/" origo/__init__.py
git diff --quiet || git commit -am "chore(release): $version"
git tag -a "v$version" -m "Origo $version"
git push origin main "v$version"

sha=$(curl -fsSL "$repo/archive/refs/tags/v$version.tar.gz" | shasum -a 256 | cut -d' ' -f1)
sed -i '' -e "s|^  url \".*\"|  url \"$repo/archive/refs/tags/v$version.tar.gz\"|" -e "s|^  sha256 \".*\"|  sha256 \"$sha\"|" Formula/origo.rb
git commit -am "build(formula): point to $version"
git push origin main
awk -v v="## [$version]" 'index($0, v) == 1 {on=1; next} /^## / || /^\[.*\]: / {on=0} on' CHANGELOG.md | gh release create "v$version" --title "Origo $version" --notes-file -
