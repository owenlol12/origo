#!/bin/sh
# Each code change goes through a pull request and the required checks. See CONTRIBUTING.md.
set -eu
cd "$(dirname "$0")/.."
usage() { echo "Usage: packaging/release.sh {prepare|formula|publish} 1.2.0" >&2; exit 1; }
[ "$#" -eq 2 ] || usage
step=$1
version=$2
branch=$(git branch --show-current)
repo=https://github.com/owenlol12/origo
case "$step" in
  prepare|formula)
    [ -n "$branch" ] && [ "$branch" != main ] || { echo "Use a release branch." >&2; exit 1; }
    ;;
  publish)
    [ "$branch" = main ] && [ -z "$(git status --porcelain)" ] || { echo "Use a clean main." >&2; exit 1; }
    [ "$(git rev-parse HEAD)" = "$(git ls-remote origin refs/heads/main | cut -f1)" ] || { echo "Update main." >&2; exit 1; }
    ;;
  *) usage ;;
esac

if [ "$step" = prepare ]; then
  .venv/bin/python packaging/check_release.py --release="$version"
  node --test tests/test_ui.cjs
  .venv/bin/python -m unittest discover tests
  sed -i '' "s/^__version__ = .*/__version__ = \"$version\"/" origo/__init__.py
  echo "Commit the changelog and version, then merge through a checked pull request."
  exit 0
fi

[ "$version" = "$(sed -n 's/^__version__ = "\(.*\)"/\1/p' origo/__init__.py)" ] || usage
git merge-base --is-ancestor "refs/tags/v$version" HEAD
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
url="$repo/archive/refs/tags/v$version.tar.gz"
curl -fsSL --retry 3 -o "$archive" "$url"
[ -s "$archive" ] || { echo "The release archive is empty." >&2; exit 1; }
gzip -t "$archive"
tar -tzf "$archive" >/dev/null
tar -xOzf "$archive" "origo-$version/origo/__init__.py" | cmp - origo/__init__.py
sha=$(shasum -a 256 "$archive")
sha=${sha%% *}
if [ "$step" = formula ]; then
  sed -i '' -e "s|^  url \".*\"|  url \"$url\"|" -e "s|^  sha256 \".*\"|  sha256 \"$sha\"|" Formula/origo.rb
  echo "Commit Formula/origo.rb and merge through a checked pull request."
  exit 0
fi

grep -Fqx "  url \"$url\"" Formula/origo.rb
grep -Fqx "  sha256 \"$sha\"" Formula/origo.rb
notes=$(awk -v v="## [$version] - " 'index($0, v) == 1 {on=1; next} /^## / || /^\[.*\]: / {on=0} on' CHANGELOG.md)
[ -n "$notes" ] || { echo "Add release notes to CHANGELOG.md first." >&2; exit 1; }
printf '%s\n' "$notes" | gh release create "v$version" --repo owenlol12/origo --verify-tag --title "Origo $version" --notes-file -
