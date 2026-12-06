#!/bin/sh
# The egress proxy of the agents network (compose profile "egress", ADR-116): it builds the configuration of Squid from the operator's
# list of allowed hosts and starts Squid. Pure POSIX sh, because the image has no other tools.
#
# The list (EGRESS_ALLOW_FILE) has one entry per line; "#" starts a comment:
#   github.com                  a name: CONNECT on port 443 only (a TLS tunnel; the proxy sees the name and the port, never the content);
#                               ".example.com" also allows every name below it
#   host.docker.internal:4000   a name and a port: any request to that port, also plain HTTP, and also at a private address (the one way
#                               to a model server on the Docker host or in a network of its own)
# A name without a port is refused when it resolves to a private or local address (a name that points inwards cannot be used to get in).
# An IP address is not an entry: use a name. A line that is none of these stops the start with the line's number.
set -eu
set -f # no pathname expansion of the words of a line

LIST=${EGRESS_ALLOW_FILE:-/egress/allow.txt}
CONF=${EGRESS_CONF:-/tmp/squid.conf}
SQUID=${EGRESS_SQUID:-/usr/sbin/squid-gnutls}
CR=$(printf '\r')

fail() {
  printf 'egress: %s line %s: %s\n' "$LIST" "$1" "$2" >&2
  exit 1
}

[ -r "$LIST" ] || {
  printf 'egress: the list of allowed hosts %s cannot be read\n' "$LIST" >&2
  exit 1
}

names=""
ports=""
number=0
# the fixed part: no cache, no client address forwarded, the log on stdout and stderr, and the rules that do not depend on the list
cat >"$CONF" <<'HEAD'
http_port 3128
visible_hostname egress-proxy
pid_filename none
coredump_dir /tmp
cache deny all
access_log stdio:/dev/stdout squid
cache_log /dev/stderr
forwarded_for delete
via off
dns_v4_first on
shutdown_lifetime 1 seconds
pinger_enable off
acl CONNECT method CONNECT
acl tls_port port 443
acl private_dst dst 0.0.0.0/8 10.0.0.0/8 100.64.0.0/10 127.0.0.0/8 169.254.0.0/16 172.16.0.0/12 192.168.0.0/16 224.0.0.0/4 240.0.0.0/4 ::1 fc00::/7 fe80::/10
HEAD

while IFS= read -r line || [ -n "$line" ]; do
  number=$((number + 1))
  line=${line%%#*}
  line=${line%"$CR"}
  set -- $line
  [ $# -eq 0 ] && continue
  [ $# -eq 1 ] || fail "$number" "one host or host:port per line"
  entry=$1
  case $entry in
  *[!A-Za-z0-9._:-]*) fail "$number" "'$entry' is not a host name or host:port" ;;
  *:*)
    host=${entry%%:*}
    port=${entry#*:}
    with_port=1
    ;;
  *)
    host=$entry
    port=""
    with_port=0
    ;;
  esac
  case $host in
  '' | - | -* | . | *..* | *.-* | *-.* | *:*) fail "$number" "'$entry' is not a host name or host:port" ;;
  esac
  case $host in
  *[!0-9.]*) ;;
  *) fail "$number" "'$entry' is an IP address: use a name" ;;
  esac
  if [ "$with_port" -eq 0 ]; then
    names="$names $host"
    continue
  fi
  case $port in
  '' | *[!0-9]* | 0*) fail "$number" "'$entry' has no usable port" ;;
  esac
  { [ ${#port} -le 5 ] && [ "$port" -le 65535 ]; } || fail "$number" "'$entry' has no usable port"
  ports="$ports $number"
  printf 'acl entry_%s_host dstdomain %s\nacl entry_%s_port port %s\n' "$number" "$host" "$number" "$port" >>"$CONF"
done <"$LIST"

# a name that is not in the list matches nothing ("invalid" is a top-level name that is never resolved)
printf 'acl listed dstdomain .invalid%s\n' "$names" >>"$CONF"
for number in $ports; do
  printf 'http_access allow entry_%s_host entry_%s_port\n' "$number" "$number" >>"$CONF"
done
cat >>"$CONF" <<'TAIL'
http_access deny private_dst
http_access allow CONNECT tls_port listed
http_access deny all
TAIL

exec "$SQUID" -NYC -f "$CONF"
