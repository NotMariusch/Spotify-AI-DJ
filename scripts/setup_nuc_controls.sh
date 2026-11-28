#!/bin/sh
# One-time, deliberately narrow sudo permission for this service only.
set -eu
dj_user="${1:-}"
case "$dj_user" in ''|*[!a-zA-Z0-9_-]*) echo 'Supply the Linux login name.' >&2; exit 1;; esac
[ "$(id -u)" = 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
id "$dj_user" >/dev/null
[ -x /usr/bin/systemctl ]
dj_tmp=$(mktemp)
trap 'rm -f "$dj_tmp"' EXIT HUP INT TERM
printf '%s ALL=(root) NOPASSWD: /usr/bin/systemctl start spotify-dj.service, /usr/bin/systemctl stop spotify-dj.service, /usr/bin/systemctl restart spotify-dj.service\n' "$dj_user" > "$dj_tmp"
visudo -cf "$dj_tmp"
install -o root -g root -m 0440 "$dj_tmp" /etc/sudoers.d/spotify-dj-client
visudo -c
