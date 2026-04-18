# dom0: /home/user/add-mullvad-fw.sh
#!/bin/sh
set -eu

SRC_QUBE="${1:-vpn-mullvad}"    # where the mullvad_*_all.conf files live
TARGET_QUBE="${2:-vpn-mullvad}" # which qube’s firewall to modify (usually the same)
PROTO="${PROTO:-udp}"           # openvpn in your configs uses UDP

# Extract "ip<TAB>port<TAB>server" from mullvad_*_all.conf inside SRC_QUBE
LIST="$(qvm-run --pass-io "$SRC_QUBE" 'bash -lc '"'"'
  shopt -s nullglob
  awk "tolower(\$1)==\"remote\" && \$4==\"#\" { print \$2\"\t\"\$3\"\t\"\$5 }" /rw/config/vpn/mullvad_*_all.conf 2>/dev/null \
    | sort -u
'"'"')"

if [ -z "$LIST" ]; then
  echo "No endpoints found in $SRC_QUBE:/rw/config/vpn/mullvad_*_all.conf" >&2
  exit 1
fi

# Remove existing Mullvad rules (by comment prefix) to avoid duplicates
# (safe: only deletes rules whose Comment contains 'mullvad:')
for id in $(qvm-firewall "$TARGET_QUBE" list | awk '$0 ~ /mullvad:/ {print $1}'); do
  qvm-firewall "$TARGET_QUBE" del "$id"
done

# Add rules
COUNT=0
echo "$LIST" | while IFS="$(printf '\t')" read -r ip port server; do
  [ -n "$ip" ] || continue
  qvm-firewall "$TARGET_QUBE" add action=accept proto="$PROTO" dsthost="$ip" dstports="$port" comment="mullvad:$server"
  COUNT=$((COUNT+1))
  echo "Added: $ip:$port ($server)"
done
