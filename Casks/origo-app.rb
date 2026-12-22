cask "origo-app" do
  version "1.3.0"
  sha256 "e899f6445fb8a493ebc0f50b1e0580a21e1916e0fd85fc19c9ec791580e0d4ae"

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
  depends_on macos: :sonoma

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
