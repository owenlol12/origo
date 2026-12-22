#!/bin/sh
# Build Origo from this folder and install it with Homebrew. Run it again after changing the code.
# It uses a tap of its own, local/origo, so it never mixes with the published one.
set -e
cd "$(dirname "$0")/.."
export HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_ENV_HINTS=1
version=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' origo/__init__.py)
tap="$(brew --repository)/Library/Taps/local/homebrew-origo"
archive="$tap/origo-$version.tar.gz"   # kept with the formula, so "brew reinstall origo" keeps working

if brew list --full-name --formula | grep -qx "owenlol12/origo/origo"; then
  echo "The published Origo is installed. Remove it first: brew uninstall origo" >&2
  exit 1
fi
mkdir -p "$tap/Formula"
COPYFILE_DISABLE=1 tar -czf "$archive" app.py origo/*.py ui/index.html ui/app.js ui/style.css \
  origo/plugins/yt_dlp_plugins/audio.py origo/plugins/yt_dlp_plugins/postprocessor/origo.py \
  packaging/Origo.spec packaging/Origo.icns README.md LICENSE
sha=$(shasum -a 256 "$archive")
sha=${sha%% *}
# Only Origo's own lines are indented by two spaces. The ones for its parts are indented by four.
sed -e "s|^  url \".*\"|  url \"file://$archive\"|" -e "s|^  sha256 \".*\"|  sha256 \"$sha\"|" -e '/^  head /d' \
  Formula/origo.rb > "$tap/Formula/origo.rb"

if brew list origo >/dev/null 2>&1; then brew reinstall local/origo/origo; else brew install local/origo/origo; fi
# Never touch a standalone copy: a link would land inside it and break its signature.
if [ -L /Applications/Origo.app ] || [ ! -e /Applications/Origo.app ]; then
  ln -sfn "$(brew --prefix)/opt/origo/Origo.app" /Applications/Origo.app
fi
rm -f "$(brew --cache)"/origo--* "$(brew --cache)"/downloads/*--origo-"$version".tar.gz
