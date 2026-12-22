# The standalone Origo, for people who want Homebrew to install it. "brew install owenlol12/origo/origo" builds the other one.
# packaging/release.sh fills this in and saves it as Casks/origo-app.rb once the download is public.
cask "origo-app" do
  version "VERSION"
  sha256 "SHA256"

  url "https://github.com/owenlol12/origo/releases/download/v#{version}/Origo-#{version}.dmg"
  name "Origo"
  desc "Save links or convert files in the exact video, audio or image format you need"
  homepage "https://github.com/owenlol12/origo"

  livecheck do
    url :url
    strategy :github_latest
  end

  auto_updates true
  depends_on arch: :arm64
  depends_on macos: ">= :sonoma"

  app "Origo.app"

  uninstall quit: "io.github.owenlol12.origo"

  zap trash: [
    "~/Library/Application Support/Origo",
    "~/Library/Caches/io.github.owenlol12.origo",
    "~/Library/HTTPStorages/io.github.owenlol12.origo",
    "~/Library/Preferences/io.github.owenlol12.origo.plist",
    "~/Library/Services/Convert with Origo.workflow",
    "~/Library/WebKit/io.github.owenlol12.origo",
  ]

  caveats <<~TEXT
    This copy has everything it needs and updates itself.
    If you also have the "origo" formula, remove that one so Finder lists Origo once:
      brew uninstall --formula origo
  TEXT
end
