#!/bin/sh
# Builds the standalone Origo.app and its disk image from pinned sources, without Homebrew. It needs an Apple silicon Mac
# and Apple's command line tools. Everything lands in build/standalone and dist/standalone.
#
#   packaging/standalone/build.sh                      signed for this Mac only, for testing
#   ORIGO_TEAM=TEAMID packaging/standalone/build.sh    signed and notarized through Xcode, for a release
set -eu
cd "$(dirname "$0")/../.."
root=$PWD
work=$root/build/standalone
cache=${ORIGO_CACHE:-$work/cache}
here=packaging/standalone
mkdir -p "$work" "$cache"

# A portable Python that runs on macOS 14. Homebrew's needs the macOS version it was built on.
field() { sed -n "s/.*\"name\": \"Python\".*\"$1\": \"\([^\"]*\)\".*/\1/p" $here/sources.json; }
url=$(field url)
sum=$(field sha256)
archive=$cache/${url##*/}
if ! echo "$sum  $archive" | shasum -a 256 -c - >/dev/null 2>&1; then
  curl -fsSL --retry 3 -o "$archive" "$url"
  echo "$sum  $archive" | shasum -a 256 -c - >/dev/null
fi
stamp=$(cat $here/requirements.txt $here/build.sh $here/sources.json | shasum -a 256)
if [ "$(cat "$work/python.stamp" 2>/dev/null)" != "$stamp" ]; then
  rm -rf "$work/python" "$work/venv"
  tar -xzf "$archive" -C "$work"
  "$work/python/bin/python3" -m venv "$work/venv"
  # setuptools first: proxy_tools only comes as source, and it shouldn't fetch an unpinned one to build with.
  grep '^setuptools==' $here/requirements.txt > "$work/setuptools.txt"
  "$work/venv/bin/pip" install -q --require-hashes -r "$work/setuptools.txt"
  "$work/venv/bin/pip" install -q --require-hashes --no-build-isolation --only-binary :all: --no-binary proxy_tools \
    -r $here/requirements.txt
  echo "$stamp" > "$work/python.stamp"
fi

# The native tools take a few minutes, so keep them until something about them changes.
stamp=$(cat $here/native.py $here/js.c $here/sources.json | shasum -a 256)
if [ "$(cat "$work/native.stamp" 2>/dev/null)" != "$stamp" ]; then
  rm -rf "$work/native"
  "$work/venv/bin/python" $here/native.py --work "$work/native" --cache "$cache" --out "$work/helpers"
  echo "$stamp" > "$work/native.stamp"
fi

export ORIGO_STANDALONE=1 PYINSTALLER_CONFIG_DIR="$work/pyinstaller" SOURCE_DATE_EPOCH="$(git log -1 --format=%ct)"
"$work/venv/bin/pyinstaller" --noconfirm --log-level WARN --workpath "$work/bundle" --distpath "$work/dist" packaging/Origo.spec
exec "$work/venv/bin/python" $here/package.py --work "$work" --cache "$cache" --out "$root/dist/standalone"
