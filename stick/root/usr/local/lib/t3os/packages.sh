# shellcheck shell=bash disable=SC2034 # the scripts that load this use the lists
# The apt packages of t3os. First boot and t3os-desktop-setup install them. stick/layer.sh
# puts the same ones into the installer, so that first boot finds them there.

# kdump holds 512 MB of RAM for crash dumps that nobody reads.
unwanted_packages=(snapd kdump-tools)

# Common dev tools, avahi for <name>.local, and iw for the Wi-Fi power-saving hook.
# ffmpeg from here skips a GitHub binary download in install-linux-user.sh, which has
# failed before.
base_packages=(git gh git-lfs curl wget jq ripgrep fd-find tmux btop
  build-essential python3 python3-venv python3-pip unzip bc file bsdextrautils
  dnsutils time xvfb xauth hyperfine imagemagick sqlite3 golang-go avahi-daemon
  iw python-is-python3 python3-pil ffmpeg)

# The newest Canonical-signed kernel for 26.04 (Secure Boot keeps working).
# t3os-kernel.sources takes it from 26.10 (Linux 7.3), so the bundled kernel
# and drivers such as the MT7902 Wi-Fi get updates. Image only: the
# linux-generic metapackage wants 26.10 headers, which the pin keeps out.
kernel_package=linux-image-generic-hwe-26.04-edge

# The agent screen.
screen_packages=(tigervnc-standalone-server tigervnc-tools tigervnc-viewer openbox tint2 feh xterm
  xdotool x11-utils x11-xserver-utils dbus-x11 at-spi2-core python3-pyatspi
  fonts-noto-core fonts-noto-mono fonts-liberation2 fonts-dejavu-core fonts-dejavu-mono mesa-utils vulkan-tools)

# Build packages for Electron apps such as the T3 Code desktop app
# (its docs/operations/development.md): libsecret headers, pkg-config. It also needs Rust,
# see install_rust.
electron_packages=(libsecret-1-dev pkg-config)

# What Chrome and Playwright's Chromium need from Ubuntu. Only the layer uses this list.
# First boot asks the browsers themselves, so a missing name costs only a download.
browser_packages=(ca-certificates fonts-liberation libcurl4t64 libgtk-3-0t64 libvulkan1 xdg-utils
  libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3
  libdrm2 libgbm1 libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 libxcb1 libxcomposite1
  libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 fonts-noto-color-emoji fonts-unifont
  libfontconfig1 libfreetype6 xfonts-cyrillic xfonts-scalable fonts-ipafont-gothic fonts-wqy-zenhei
  fonts-tlwg-loma-otf fonts-freefont-ttf)

# GitHub CLI from GitHub's own repo. Ubuntu's gh lags behind, but it will do on a
# network that blocks GitHub's.
add_github_source() {
  install -d -m 755 /etc/apt/keyrings
  if curl -fsSL -o /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    https://cli.github.com/packages/githubcli-archive-keyring.gpg; then
    echo 'deb [signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main' \
      >/etc/apt/sources.list.d/github-cli.list
  fi
}

remove_rust() {
  find /usr/local/bin /usr/local/share/man -lname '/usr/local/lib/rust/*' -delete
  rm -rf /usr/local/lib/rust
}

# Rust from the Rust project, because Ubuntu's build of the same version compiles slower. In
# /usr/local, where services and sudo find it too. The links come last, cargo as the very last:
# half of an install, also from a power cut or a full disk, must not hide Ubuntu's Rust.
install_rust() (
  local url=https://static.rust-lang.org/dist target=x86_64-unknown-linux-gnu rust=/usr/local/lib/rust ok=1 version part
  umask 022
  remove_rust
  mkdir -p "$rust"
  version=$(curl -fsSL "$url/channel-rust-stable.toml" |
    sed -n '/^\[pkg\.rust\]$/,/^version/s/^version = "\([0-9.]*\) .*/\1/p') || ok=
  for part in rustc/rustc "rust-std/rust-std-$target" cargo/cargo; do
    [[ -z $ok ]] || curl -fsSL "$url/${part%/*}-$version-$target.tar.xz" |
      tar -xJ --no-same-owner --strip-components=2 -C "$rust" "${part%/*}-$version-$target/${part#*/}" || ok=
  done
  if [[ -n $ok ]] && sync -f "$rust" && cp -rsf "$rust/share/man" /usr/local/share/ &&
    ln -sf "$rust"/bin/rust* /usr/local/bin/ && ln -sf "$rust/bin/cargo" /usr/local/bin/; then return; fi
  remove_rust
  return 1
)
