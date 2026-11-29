#!/bin/sh
# Ubuntu 24.04 only: official signed stable packages, no router port forwarding.
set -eu
[ "$(id -u)" = 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
. /etc/os-release
[ "$ID" = ubuntu ] && [ "$VERSION_CODENAME" = noble ] || {
    echo 'This helper requires Ubuntu 24.04 (noble).' >&2; exit 1;
}
dj_tmp=$(mktemp -d)
trap 'rm -rf "$dj_tmp"' EXIT HUP INT TERM
curl --fail --silent --show-error --location https://pkgs.tailscale.com/stable/ubuntu/noble.noarmor.gpg -o "$dj_tmp/key"
curl --fail --silent --show-error --location https://pkgs.tailscale.com/stable/ubuntu/noble.tailscale-keyring.list -o "$dj_tmp/source"
install -d -m 0755 /usr/share/keyrings
install -m 0644 "$dj_tmp/key" /usr/share/keyrings/tailscale-archive-keyring.gpg
install -m 0644 "$dj_tmp/source" /etc/apt/sources.list.d/tailscale.list
apt-get update
apt-get install -y tailscale
systemctl enable --now tailscaled
echo 'Installed. Next: sudo tailscale up (open the displayed login URL yourself).'
