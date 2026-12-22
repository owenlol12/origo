#!/bin/sh
# Each code change goes through a pull request and the required checks. See CONTRIBUTING.md.
set -eu
cd "$(dirname "$0")/.."
usage() { echo "Usage: packaging/release.sh {prepare|draft|publish|formula} 1.2.0" >&2; exit 1; }
fail() { echo "$1" >&2; exit 1; }
[ "$#" -eq 2 ] || usage
step=$1
version=$2
branch=$(git branch --show-current)
repo=https://github.com/owenlol12/origo
image=dist/standalone/Origo-$version.dmg
extra=dist/standalone/Origo-$version-sources.tar
feed=dist/standalone/feed/appcast.xml
case "$step" in
  prepare|formula)
    [ -n "$branch" ] && [ "$branch" != main ] || fail "Use a release branch."
    ;;
  draft|publish)
    [ "$branch" = main ] && [ -z "$(git status --porcelain)" ] || fail "Use a clean main."
    [ "$(git rev-parse HEAD)" = "$(git ls-remote origin refs/heads/main | cut -f1)" ] || fail "Update main."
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
digest() { shasum -a 256 "$1" | cut -d' ' -f1; }
uploaded() { gh release view "v$version" --repo owenlol12/origo --json isDraft,assets --jq "$1"; }

if [ "$step" = draft ]; then
  [ "$(git rev-parse HEAD)" = "$(git rev-parse "refs/tags/v$version^{commit}")" ] || fail "Check out the tagged commit."
  notes=$(awk -v v="## [$version] - " 'index($0, v) == 1 {on=1; next} /^## / || /^\[.*\]: / {on=0} on' CHANGELOG.md)
  [ -n "$notes" ] || fail "Add release notes to CHANGELOG.md first."
  # Only a download that Apple has notarized may go out.
  mount=$(mktemp -d)
  hdiutil attach -quiet -nobrowse -readonly -mountpoint "$mount" "$image"
  trap 'hdiutil detach -quiet "$mount"' EXIT
  xcrun stapler validate "$mount/Origo.app"
  spctl --assess --type execute "$mount/Origo.app"
  [ "$(plutil -extract CFBundleShortVersionString raw "$mount/Origo.app/Contents/Info.plist")" = "$version" ] || fail "Rebuild the app."
  rm -rf "${feed%/*}" build/standalone/sparkle
  mkdir -p "${feed%/*}" build/standalone/sparkle
  ln "$image" "${feed%/*}/"
  printf '%s\n' "$notes" | sed -e 's/^### //' -e 's/\*\*//g' > "${feed%/*}/Origo-$version.txt"
  sparkle=$(sed -n 's|.*"name": "Sparkle".*/\(Sparkle-[0-9.]*\.tar\.xz\)".*|\1|p' packaging/standalone/sources.json)
  tar -xJf "${ORIGO_CACHE:-build/standalone/cache}/$sparkle" -C build/standalone/sparkle
  build/standalone/sparkle/bin/generate_appcast --account io.github.owenlol12.origo --embed-release-notes \
    --maximum-deltas 0 --download-url-prefix "$repo/releases/download/v$version/" --link "$repo" "${feed%/*}"
  grep -q 'sparkle:edSignature=' "$feed" || fail "The feed isn't signed."
  build/standalone/sparkle/bin/sign_update --account io.github.owenlol12.origo --verify "$feed"
  printf '%s\n' "$notes" | gh release create "v$version" --repo owenlol12/origo --draft --verify-tag \
    --title "Origo $version" --notes-file - "$image" "$extra" "$feed"
  echo "Check the draft, then run packaging/release.sh publish $version"
  exit 0
fi

if [ "$step" = publish ]; then
  [ "$(uploaded .isDraft)" = true ] || fail "Create the draft first."
  for file in "$image" "$extra" "$feed"; do
    [ "$(uploaded ".assets[] | select(.name == \"${file##*/}\") | .digest")" = "sha256:$(digest "$file")" ] \
      || fail "${file##*/} doesn't match its upload."
  done
  gh release edit "v$version" --repo owenlol12/origo --draft=false --latest
  curl -fsSL --retry 5 --retry-all-errors "$repo/releases/latest/download/appcast.xml" | cmp - "$feed"
  echo "The standalone app is out. Create a branch and run packaging/release.sh formula $version"
  exit 0
fi

folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
archive=$folder/source.tar.gz
url="$repo/archive/refs/tags/v$version.tar.gz"
curl -fsSL --retry 3 -o "$archive" "$url"
[ -s "$archive" ] || fail "The release archive is empty."
gzip -t "$archive"
tar -tzf "$archive" >/dev/null
tar -xOzf "$archive" "origo-$version/origo/__init__.py" | cmp - origo/__init__.py
curl -fsSL --retry 3 -o "$folder/Origo.dmg" "$repo/releases/download/v$version/Origo-$version.dmg"
hdiutil verify -quiet "$folder/Origo.dmg"
sed -i '' -e "s|^  url \".*\"|  url \"$url\"|" -e "s|^  sha256 \".*\"|  sha256 \"$(digest "$archive")\"|" Formula/origo.rb
mkdir -p Casks
sed -e '1,2d' -e "s/VERSION/$version/" -e "s/SHA256/$(digest "$folder/Origo.dmg")/" packaging/standalone/origo-app.rb > Casks/origo-app.rb
echo "Commit Formula/origo.rb and Casks/origo-app.rb, and merge through a checked pull request."
