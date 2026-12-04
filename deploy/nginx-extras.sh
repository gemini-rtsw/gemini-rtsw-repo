#!/bin/sh
# Stage this host's extra nginx rules for the rpm-repo container, but only if
# nginx accepts them. Runs as root from rpm-repo-mirror.service before the
# container starts.
#
#   /etc/rpm-repo-mirror/nginx.d/*.conf   what the admin wants added
#   /run/rpm-repo-mirror/nginx.d/         what the container gets (mounted
#                                         at /etc/nginx/rpm-repo.d, included
#                                         inside the repo's server block)
#
# The rule here: extras must never stop the repo. On ANY doubt (no rules, a
# rule nginx rejects, docker trouble) the staged dir is left empty and the
# repo starts exactly as it would without this feature. The check runs the
# same image with the same kind of mount as the real container, so a rule
# that passes here is a rule the real nginx will load. This script always
# exits 0, and the unit ignores its exit status anyway.
set -u

SRC=${EXTRAS_SRC:-/etc/rpm-repo-mirror/nginx.d}
RUN=${EXTRAS_RUN:-/run/rpm-repo-mirror}
DST=$RUN/nginx.d
IMAGE=${IMAGE:-ghcr.io/gemini-rtsw/rpm-repo:latest}

say() { echo "rpm-repo-mirror: $*" >&2; }

# Start from empty: whatever happens next, a stale rule never survives.
rm -rf "$DST" 2>/dev/null
mkdir -p "$DST" || { say "cannot create $DST; starting without extra rules"; exit 0; }

set -- "$SRC"/*.conf
[ -e "$1" ] || exit 0   # nothing to add: the normal case

STAGE=$(mktemp -d "$RUN/check.XXXXXX") || { say "cannot stage extra rules; starting without them"; exit 0; }
trap 'rm -rf "$STAGE"' EXIT
if ! cp -- "$@" "$STAGE"/; then
    say "cannot copy $SRC/*.conf; starting without extra rules"
    exit 0
fi
chmod 0755 "$STAGE"; chmod 0644 "$STAGE"/*.conf

if out=$(timeout 120 docker run --rm --network none \
        -v "$STAGE:/etc/nginx/rpm-repo.d:ro" --entrypoint nginx "$IMAGE" -t 2>&1); then
    mv "$STAGE"/*.conf "$DST"/ || { rm -f "$DST"/*.conf; say "cannot stage extra rules; starting without them"; exit 0; }
    say "extra nginx rules loaded: $(cd "$DST" && echo *.conf)"
else
    say "ERROR: nginx rejected the rules in $SRC, so the repo starts WITHOUT them:"
    printf '%s\n' "$out" | sed 's/^/  /' >&2
    say "Fix them, then: sudo systemctl restart rpm-repo-mirror"
fi
exit 0
