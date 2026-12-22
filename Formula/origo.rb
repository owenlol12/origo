# Homebrew formula for Origo. This repository is its own tap:
#   brew tap owenlol12/origo https://github.com/owenlol12/origo
#   brew install owenlol12/origo/origo
# packaging/release.sh updates url and sha256. packaging/install.sh swaps in the code on this Mac instead.
class Origo < Formula
  desc "Save links or convert files in the exact video, audio or image format you need"
  homepage "https://github.com/owenlol12/origo"
  url "https://github.com/owenlol12/origo/archive/refs/tags/v1.3.0.tar.gz"
  sha256 "2e96d8f4ce3a1db9dfca8c5dc00f5057cd06dd8d394ce8d0beb7e50ff6eb6552"
  license "MIT"
  head "https://github.com/owenlol12/origo.git", branch: "main"

  depends_on "python@3.15" => :build
  depends_on arch: :arm64
  depends_on "ffmpeg"
  depends_on "gallery-dl"
  depends_on :macos
  depends_on "webp"
  depends_on "yt-dlp"

  resource "altgraph" do
    url "https://files.pythonhosted.org/packages/a9/ba/000a1996d4308bc65120167c21241a3b205464a2e0b58deda26ae8ac21d1/altgraph-0.17.5-py2.py3-none-any.whl", using: :nounzip
    sha256 "f3a22400bce1b0c701683820ac4f3b159cd301acab067c51c653e06961600597"
  end

  resource "bottle" do
    url "https://files.pythonhosted.org/packages/e2/6c/8c8b179c5056c278d83fa087cb1b0eec264ee3c9b8dfe374038ea75b79fb/bottle-0.13.5-py2.py3-none-any.whl", using: :nounzip
    sha256 "34b4b21ca35a387d7870a5d05550620eb4eedc19210b8746040f809358f7ffa8"
  end

  resource "macholib" do
    url "https://files.pythonhosted.org/packages/c7/d1/a9f36f8ecdf0fb7c9b1e78c8d7af12b8c8754e74851ac7b94a8305540fc7/macholib-1.16.4-py2.py3-none-any.whl", using: :nounzip
    sha256 "da1a3fa8266e30f0ce7e97c6a54eefaae8edd1e5f86f3eb8b95457cae90265ea"
  end

  resource "packaging" do
    url "https://files.pythonhosted.org/packages/ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl", using: :nounzip
    sha256 "81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2"
  end

  resource "proxy-tools" do
    url "https://files.pythonhosted.org/packages/f2/cf/77d3e19b7fabd03895caca7857ef51e4c409e0ca6b37ee6e9f7daa50b642/proxy_tools-0.1.0.tar.gz", using: :nounzip
    sha256 "ccb3751f529c047e2d8a58440d86b205303cf0fe8146f784d1cbcd94f0a28010"
  end

  resource "pyinstaller" do
    url "https://files.pythonhosted.org/packages/ec/af/898f70947e27f8e65d55183c780e77112e023c0b4a6fba6255d4d563a27d/pyinstaller-6.22.3-py3-none-macosx_10_13_universal2.whl", using: :nounzip
    sha256 "052f4a1cd4f81092ccb7a18fe8ebc9ecf832a5917317e39fb3775af4e959b253"
  end

  resource "pyinstaller-hooks-contrib" do
    url "https://files.pythonhosted.org/packages/7d/4b/999373355238e75063445b3ac917c03047a4e9ced0e9d470180553a0c250/pyinstaller_hooks_contrib-2026.11-py3-none-any.whl", using: :nounzip
    sha256 "20709535dc4e30d19b1767097ce622f40e12c3112b88d084a1289d01f1183f1b"
  end

  resource "pyobjc-core" do
    url "https://files.pythonhosted.org/packages/57/7b/95f3b7efb688854077539dc045ff4bfb9747cdcf0fe02834e19f6f98681d/pyobjc_core-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "3eaf6cff348f9237ab6a8052aaae028390283ef9f5832edd3d69ef474b5de73a"
  end

  resource "pyobjc-framework-Cocoa" do
    url "https://files.pythonhosted.org/packages/e1/f8/11406cb3d91847ea9fd878dadba5a55c0e0e51bc33ab9ba9445512b36d2c/pyobjc_framework_cocoa-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "62094842ff8c139d9468b7278c8e49659beffd8b24f7743c542913b5222d45d0"
  end

  resource "pyobjc-framework-Quartz" do
    url "https://files.pythonhosted.org/packages/c8/aa/36b554f3d15795cbddc93263137387e9e4dcaab68b6664113f7f940c57a2/pyobjc_framework_quartz-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "65dd5606ca56b5b3fec2b5dff88df24fc4cd937da22eb0b3b18df9868e39459e"
  end

  resource "pyobjc-framework-Security" do
    url "https://files.pythonhosted.org/packages/98/7b/38e428f0c0cc00b4f42f032e5f3151be122ac818438bc16d4422869f6b5b/pyobjc_framework_security-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "1e60291312723dfcaf357572aed4a1652250708d026bd2ea8eef27a4e734bcf0"
  end

  resource "pyobjc-framework-UniformTypeIdentifiers" do
    url "https://files.pythonhosted.org/packages/87/cc/22067a1a750e94a361019a2bb8f2c09a7b4ecc6bf50a72bedced060042f7/pyobjc_framework_uniformtypeidentifiers-13.1-py2.py3-none-any.whl", using: :nounzip
    sha256 "ce86daab419e96faece6dc6a707f4173cc4823ccdd7649e17fc36d08b8e632c6"
  end

  resource "pyobjc-framework-UserNotifications" do
    url "https://files.pythonhosted.org/packages/b3/cb/056ff9e96996c8423045b91ee17d3f4886e5a7c6179d6f5404b6bc71bf45/pyobjc_framework_usernotifications-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "a71a9bee7c015dfcf20e2e165a752646d0c410f907d46b9e960b0c5c42c80a58"
  end

  resource "pyobjc-framework-WebKit" do
    url "https://files.pythonhosted.org/packages/5e/83/aa6da5b12bfe3eb20b512ab896cf5d5b93aaafe4fa997d2e9265cf428ab4/pyobjc_framework_webkit-13.1-cp315-cp315-macosx_10_15_universal2.whl", using: :nounzip
    sha256 "b91564aab899665ea70556bb9fe83c97df6cf3c7d85fb76600e67678bbca534b"
  end

  resource "pywebview" do
    url "https://files.pythonhosted.org/packages/3d/25/9491695c22c4842c5b3903b4dc172e0eecf67a27c0af34a71512c9b76a0a/pywebview-6.2.1-py3-none-any.whl", using: :nounzip
    sha256 "9d07275f53894ab4d5e2e0e996227193e7187dec276d9b624dccbce029216b46"
  end

  resource "setuptools" do
    url "https://files.pythonhosted.org/packages/ef/55/6dc6d6bb953bdfc52519a0059592c52b6e3b8ad51cf8256dffceb55b0610/setuptools-84.2.1-py3-none-any.whl", using: :nounzip
    sha256 "ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2"
  end

  resource "typing-extensions" do
    url "https://files.pythonhosted.org/packages/49/d3/b8441a820a491ddfc024b0b0cf0393375b75ea13866d9c66727e54c2fc80/typing_extensions-4.16.0-py3-none-any.whl", using: :nounzip
    sha256 "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8"
  end

  def install
    resources.each { |r| r.stage { (buildpath/"parts").install Dir["*"] } }
    system formula_opt_bin("python@3.15")/"python3.15", "-m", "venv", "venv"
    pip = ["venv/bin/pip", "install", "--no-index", "--no-deps", "--no-build-isolation", "--no-cache-dir"]
    system(*pip, *Dir["parts/setuptools-*"])
    system(*pip, *(Dir["parts/*"] - Dir["parts/setuptools-*"]))

    ENV["PYINSTALLER_CONFIG_DIR"] = buildpath/"pyinstaller"
    system "venv/bin/pyinstaller", "--noconfirm", "packaging/Origo.spec"
    prefix.install "dist/Origo.app"
    (bin/"origo").write <<~SH
      #!/bin/sh
      exec open -a "#{opt_prefix}/Origo.app"
    SH
  end

  # Homebrew adjusts library paths after install, which breaks the app's signature. Sign it again for this Mac.
  # The second signature identifies Origo by name. Otherwise macOS sees every update as a new app and asks about
  # Downloads again.
  post_install_steps do
    run "/usr/bin/codesign", args: ["--force", "--deep", "--sign", "-", "{{prefix}}/Origo.app"]
    run "/usr/bin/codesign", args: ["--force", "--sign", "-", "--requirements",
                                    "=designated => identifier \"io.github.owenlol12.origo\"", "{{prefix}}/Origo.app"]
  end

  def caveats
    <<~TEXT
      Open Origo with:
        origo
      To keep it in your Applications folder too, unless the standalone Origo is already there:
        ln -sfn #{opt_prefix}/Origo.app /Applications/Origo.app
      If you uninstall Origo, delete that link as well.
      Origo keeps itself and its downloaders up to date. You can turn that off in its settings.
    TEXT
  end

  test do
    assert_match version.to_s, shell_output("plutil -p #{prefix}/Origo.app/Contents/Info.plist")
  end
end
