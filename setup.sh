#!/usr/bin/env bash
# setup.sh -- from a fresh clone to a running Whetstone.
#
#   ./setup.sh           check this machine, ask a few questions, install, start
#   ./setup.sh --check   only check; changes nothing
#
# Why it exists: the install was 14 commands whose order matters, and the
# mistakes were quiet ones. Skip the bracket rules and every deck reads as
# bracket 1-2; start `web` without `cron` and the data freezes the day you
# installed. docs/install.md still walks through the same steps by hand.
#
# - It never installs Docker. That needs root and differs on every system, so
#   a missing piece is named, with where to get it, and nothing is changed.
# - It never edits a .env that exists. Your settings are yours.
# - Run it again after a failure and it continues: scripts/setup_state.py says
#   which steps finished, so 860 MB of downloads are not repeated.
#
# Bash 3.2 compatible on purpose, because that is what macOS ships: no
# associative arrays, no ${x,,}, and no empty-array expansion under `set -u`.
set -euo pipefail

# Measured 2026-12-16 on an empty install: 1.5 GB of data (860 MB of it
# downloads) and a 0.4 GB image. The rest is the build's own layers and room to
# grow: the nightly refresh keeps up to 100 MB of card files a day.
NEED_GB=5
PROBLEMS=0
STATE=""
MISSED=""

if [ -t 1 ]; then B=$'\033[1m' G=$'\033[32m' Y=$'\033[33m' R=$'\033[31m' N=$'\033[0m'
else B="" G="" Y="" R="" N=""; fi
say()  { printf '%s\n' "$*"; }
head_() { printf '\n%s%s%s\n' "$B" "$*" "$N"; }
ok()   { printf '  %sok%s    %s\n' "$G" "$N" "$*"; }
warn() { printf '  %snote%s  %s\n' "$Y" "$N" "$1"; shift; for l in "$@"; do printf '        %s\n' "$l"; done; }
bad()  { PROBLEMS=$((PROBLEMS + 1)); printf '  %sfix%s   %s\n' "$R" "$N" "$1"; shift; for l in "$@"; do printf '        %s\n' "$l"; done; }
die()  { printf '\n%s%s%s\n' "$R" "$1" "$N" >&2; shift; for l in "$@"; do printf '%s\n' "$l" >&2; done; exit 1; }

# ---------------------------------------------------------------- settings

# What Compose will use for a setting: the shell wins over .env, as it does there.
setting() {  # NAME default
  local v="${!1:-}"
  if [ -z "$v" ] && [ -f .env ]; then
    v="$(sed -n "s/^$1=//p" .env | tail -n 1)"
  fi
  printf '%s' "${v:-$2}"
}

# ------------------------------------------------------------------ checks

check_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    bad "Docker isn't installed." \
        "Get it from https://docs.docker.com/get-started/get-docker/ and run this again."
    return 0
  fi
  local out
  if ! out="$(docker version --format '{{.Server.Version}}' 2>&1)"; then
    case "$out" in
      *"permission denied"*)
        bad "Docker is installed, but your user isn't allowed to use it." \
            "See https://docs.docker.com/engine/install/linux-postinstall/ then sign out and back in." ;;
      *)
        bad "Docker is installed, but it isn't running." \
            "Linux: sudo systemctl start docker     Mac or Windows: open Docker Desktop." ;;
    esac
    return 0
  fi
  ok "Docker $out"
  if ! out="$(docker compose version --short 2>/dev/null)"; then
    bad "The Docker Compose plugin is missing (docker compose, not docker-compose)." \
        "See https://docs.docker.com/compose/install/linux/"
    return 0
  fi
  ok "Docker Compose ${out#v}"
}

check_machine() {
  case "$(uname -m)" in
    x86_64|amd64|arm64|aarch64) ok "$(uname -s) on $(uname -m)" ;;
    *) bad "This machine is $(uname -m). Whetstone builds for 64-bit Intel/AMD and ARM only." ;;
  esac
}

check_disk() {
  local free used need
  free="$(df -Pk . | awk 'NR==2 {print $4}')"
  # What an earlier, unfinished run already downloaded doesn't need room again.
  used="$( { du -sk data 2>/dev/null || true; } | awk '{print $1}')"
  need=$((NEED_GB * 1024 * 1024 - ${used:-0}))
  if [ "$free" -lt "$need" ]; then
    bad "Only $((free / 1024 / 1024)) GB free here. The card data and the image need about $NEED_GB GB."
  else
    ok "$((free / 1024 / 1024)) GB free"
  fi
}

check_network() {
  if ! command -v curl >/dev/null 2>&1; then
    bad "curl isn't installed." "The card scanner's files are fetched with it. Install it with your package manager."
    return 0
  fi
  local host down=""
  # Any answer at all means the host is reachable, whatever its status code.
  for host in api.scryfall.com mtgjson.com json.commanderspellbook.com api.github.com; do
    curl -s -o /dev/null --max-time 15 "https://$host/" || down="$down $host"
  done
  if [ -n "$down" ]; then
    bad "Can't reach:$down" "The card data comes from there. Check the network, DNS or firewall."
  else
    ok "Card data sources reachable"
  fi
}

port_busy() {  # address port
  local at="$1"
  [ "$at" = "0.0.0.0" ] && at=127.0.0.1
  (exec 3<>"/dev/tcp/$at/$2") 2>/dev/null
}

# Our own running copy is not a conflict, or a second run could never finish.
port_is_ours() {  # service container-port port
  docker compose port "$1" "$2" 2>/dev/null | grep -q ":$3\$"
}

check_ports() {
  local bind port
  bind="$(setting DECKSMITH_BIND 127.0.0.1)"
  port="$(setting DECKSMITH_PORT 8811)"
  if ! port_busy "$bind" "$port"; then
    ok "Port $port is free"
  elif port_is_ours web 8811 "$port"; then
    ok "Port $port is Whetstone's own: it's already running"
  else
    if [ -f .env ]; then
      bad "Port $port is already in use." "Set DECKSMITH_PORT in .env to a free one."
    else
      warn "Port $port is already in use. Setup will ask for another."
    fi
  fi
  case ",$(setting COMPOSE_PROFILES '')," in
    *,https,*)
      for port in 80 443; do
        if port_busy 127.0.0.1 "$port" && ! port_is_ours https "$port" "$port"; then
          bad "Port $port is already in use, and HTTPS on your domain needs it."
        fi
      done ;;
  esac
}

# The containers write ./data as this id. Root is the exception: a root shell
# should not mean root containers, so there the files are handed to 1000.
my_uid() { if [ "$(id -u)" = 0 ]; then echo 1000; else id -u; fi; }
my_gid() { if [ "$(id -u)" = 0 ]; then echo 1000; else id -g; fi; }

check_owner() {
  [ -f .env ] || return 0
  if [ "$(setting DECKSMITH_UID 1000)" != "$(my_uid)" ]; then
    bad "Your .env runs the containers as user $(setting DECKSMITH_UID 1000), but you are $(my_uid)." \
        "They couldn't write to ./data. Put these two lines in .env:" \
        "  DECKSMITH_UID=$(my_uid)" "  DECKSMITH_GID=$(my_gid)"
  fi
}

run_checks() {
  head_ "Checking this machine"
  check_machine
  check_docker
  check_disk
  check_network
  check_ports
  check_owner
}

# --------------------------------------------------------------- questions

REPLY_=""
ask() {  # prompt default
  local hint=""
  [ -n "$2" ] && hint=" [$2]"
  printf '%s%s: ' "$1" "$hint"
  IFS= read -r REPLY_ || die "No answer, so nothing was changed."
  REPLY_="${REPLY_:-$2}"
}

tailscale_up() { command -v tailscale >/dev/null 2>&1 && tailscale ip -4 >/dev/null 2>&1; }

BIND=127.0.0.1 PORT=8811 DOMAIN="" API_KEY="" SHARE=""

ask_reach() {
  head_ "Who should be able to open Whetstone?"
  say "  1) Only this computer"
  say "  2) My Tailscale network, over HTTPS"
  say "  3) Everyone on my home network (no HTTPS: passwords cross it unencrypted)"
  say "  4) Anyone, at a domain I own, over HTTPS"
  say "The phone card scanner needs HTTPS: 2 or 4."
  while :; do
    ask "Choose 1 to 4" 1
    case "$REPLY_" in
      1) return 0 ;;
      2) if tailscale_up; then SHARE=tailnet; return 0; fi
         say "Tailscale isn't running on this machine. Start it first, or pick another." ;;
      3) BIND=0.0.0.0; return 0 ;;
      4) ask_domain; return 0 ;;
      *) say "Type a number from 1 to 4." ;;
    esac
  done
}

ask_domain() {
  say "Its DNS must already point at this machine, with ports 80 and 443 open to the internet."
  while :; do
    ask "Domain, like whetstone.example.com" ""
    DOMAIN="$(printf '%s' "$REPLY_" | tr '[:upper:]' '[:lower:]' | sed -e 's#^https\{0,1\}://##' -e 's#/.*$##')"
    if ! printf '%s' "$DOMAIN" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$'; then
      say "That isn't a full domain name."
    elif port_busy 127.0.0.1 80 || port_busy 127.0.0.1 443; then
      die "Something on this machine already uses port 80 or 443." \
          "If it's a reverse proxy, run setup again, choose 1, and point the proxy at Whetstone's port." \
          "docs/configuration.md has an example. Nothing was changed."
    else
      return 0
    fi
  done
}

ask_port() {
  while :; do
    ask "Port" "$PORT"
    if ! printf '%s' "$REPLY_" | grep -Eq '^[1-9][0-9]{0,4}$' || [ "$REPLY_" -gt 65535 ]; then
      say "A port is a number from 1 to 65535."
    elif port_busy "$BIND" "$REPLY_"; then
      say "Port $REPLY_ is already in use. Try another."
    else
      PORT="$REPLY_"; return 0
    fi
  done
}

ask_key() {
  head_ "AI features (optional)"
  say "Ask, Brew and game reviews need a paid Anthropic API key. Everything else works without one."
  say "Press Enter to skip; you can add it to .env later. Other providers: docs/configuration.md"
  while :; do
    # Not echoed: a key on the screen ends up in scrollback and screenshots.
    printf 'Anthropic API key (hidden as you type): '
    IFS= read -rs API_KEY || die "No answer, so nothing was changed."
    printf '\n'
    if [ -z "$API_KEY" ] || printf '%s' "$API_KEY" | grep -Eq '^sk-ant-[A-Za-z0-9_-]+$'; then return 0; fi
    say "That doesn't look like an Anthropic key. They start with sk-ant-."
  done
}

write_env() {
  # Built beside it and moved into place, so a half-written .env can't exist.
  # 600, because it holds the key.
  local line
  ( umask 077
    while IFS= read -r line || [ -n "$line" ]; do
      case "$line" in
        DECKSMITH_BIND=*)         line="DECKSMITH_BIND=$BIND" ;;
        DECKSMITH_PORT=*)         line="DECKSMITH_PORT=$PORT" ;;
        DECKSMITH_UID=*)          line="DECKSMITH_UID=$(my_uid)" ;;
        DECKSMITH_GID=*)          line="DECKSMITH_GID=$(my_gid)" ;;
        ANTHROPIC_API_KEY=*)      line="ANTHROPIC_API_KEY=$API_KEY" ;;
        "# DECKSMITH_DOMAIN="*)   if [ -n "$DOMAIN" ]; then line="DECKSMITH_DOMAIN=$DOMAIN"; fi ;;
        "# COMPOSE_PROFILES="*)   if [ -n "$DOMAIN" ]; then line="COMPOSE_PROFILES=https"; fi ;;
      esac
      printf '%s\n' "$line"
    done < .env.example > .env.new
    # Sharing is the last step, so the answer has to outlive a run that stopped
    # in the middle: the next one finds a .env and asks nothing.
    if [ -n "$SHARE" ]; then
      printf '\n# Read by setup.sh only: share the app with `tailscale serve`.\nDECKSMITH_SHARE=%s\n' "$SHARE" >> .env.new
    fi )
  mv .env.new .env
}

configure() {
  if [ -f .env ]; then
    head_ "Settings"
    ok "Using your .env as it is"
    return 0
  fi
  [ -t 0 ] || die "There is no .env, and no terminal to ask on." \
                  "Copy .env.example to .env, fill it in, and run this again."
  ask_reach
  # With a domain, Caddy has 80 and 443 and this port is only for this machine.
  if [ -z "$DOMAIN" ] || port_busy 127.0.0.1 "$PORT"; then ask_port; fi
  ask_key
  write_env
  say ""
  ok "Saved to .env"
}

# ----------------------------------------------------------------- install

compose() { docker compose --progress quiet "$@"; }
cli()     { compose run --rm -T decksmith "$@" </dev/null; }
state()   { STATE=" $(compose run --rm -T --entrypoint python decksmith scripts/setup_state.py </dev/null) "; }
finished() { case "$STATE" in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

stopped() {
  die "Stopped at: $1" \
      "What finished is kept. Run ./setup.sh again to continue from here." \
      "If it stops at the same place, docs/operations.md has a troubleshooting section."
}

step() {  # state-word label command...
  local word="$1" label="$2"; shift 2
  if finished "$word"; then ok "$label (already done)"; return 0; fi
  say "${B}  ..${N}    $label"
  "$@" || stopped "$label"
}

# A source the app can do without: say so at the end instead of stopping.
optional() {  # state-word label command...
  local word="$1" label="$2"; shift 2
  if finished "$word"; then ok "$label (already done)"; return 0; fi
  say "${B}  ..${N}    $label"
  "$@" || { MISSED="$MISSED
  - $label"; warn "That didn't work. Carrying on without it."; }
}

months() {  # this month and the two before it, oldest first, as "YYYY MM"
  local y m i
  y="$(date +%Y)"; m="$(date +%m)"; m="${m#0}"
  for i in 2 1 0; do
    if [ $((m - i)) -ge 1 ]; then printf '%d %02d\n' "$y" $((m - i))
    else printf '%d %02d\n' $((y - 1)) $((m - i + 12)); fi
  done
}

load_field() {  # format
  local fmt="$1" y m new=no
  while read -r y m; do
    finished "$fmt:$y-$m" || new=yes
    optional "$fmt:$y-$m" "Tournament decks: $fmt, $y-$m" cli meta ingest "$y" "$m" "$fmt"
  done <<EOF
$(months)
EOF
  # Classify whenever a month came in, or the new month stays unnamed.
  if [ "$new" = yes ]; then STATE="${STATE/ classify:$fmt / }"; fi
  optional "classify:$fmt" "Naming the $fmt archetypes" cli meta classify "$fmt"
}

make_account() {
  case "$STATE" in *" user:"*) ok "Account (already made)"; return 0 ;; esac
  if [ ! -t 0 ]; then
    warn "No terminal to ask for a password on. Make your account with:" \
         "  docker compose run --rm decksmith user add <name>" \
         "  docker compose run --rm decksmith user admin <name>"
    return 0
  fi
  head_ "Your account"
  local name try
  while :; do
    ask "Name to sign in with" "$(id -un | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-')"
    name="$(printf '%s' "$REPLY_" | tr '[:upper:]' '[:lower:]')"
    if printf '%s' "$name" | grep -Eq '^[a-z0-9][a-z0-9_-]{0,31}$'; then break; fi
    say "Letters, numbers, - and _ only, up to 32."
  done
  finished "file:$name" || compose run --rm decksmith user add "$name" || stopped "Your account"
  for try in 1 2 3; do
    state
    if finished "user:$name"; then break; fi
    say "That account has no password yet, so let's set one."
    compose run --rm decksmith user passwd "$name" || true
  done
  state
  finished "user:$name" || stopped "Your account (no password was set)"
  finished "admin:$name" || cli user admin "$name" || stopped "Your account"
}

install_() {
  mkdir -p data/raw data/db
  if [ "$(id -u)" = 0 ]; then chown -R "$(setting DECKSMITH_UID 1000):$(setting DECKSMITH_GID 1000)" data; fi

  head_ "Building the app"
  docker compose build || stopped "Building the app"
  state

  head_ "Loading the card data (about 860 MB to download)"
  step oracle    "Cards and legality, from Scryfall"          cli ingest oracle
  step printings "Printings and prices, from Scryfall"        cli ingest printings
  step precons   "Commander precons, from MTGJSON (slow: one request each)" cli ingest precons
  step combos    "Combos, from Commander Spellbook (800 MB)"  cli ingest combos
  step roles     "Card roles, from this repository"           cli annotations import /data/annotations.json.gz
  step brackets  "Commander bracket rules"                    compose run --rm -T --entrypoint python decksmith scripts/seed_brackets.py
  optional arena-ids "Card ids for reading MTG Arena logs"    cli ingest arena-ids

  head_ "Loading the tournament field (the last three months)"
  load_field modern
  load_field standard
  optional historic "Historic events, from magic.gg"          cli meta ingest historic

  head_ "Card scanner"
  if ./scripts/seed-scan-assets.sh >/dev/null; then ok "Scanner files are in data/scan"
  else MISSED="$MISSED
  - The phone card scanner's files"; warn "That didn't work. Carrying on without it."; fi

  make_account

  head_ "Starting"
  docker compose up -d --wait || stopped "Starting the app"
}

# The https address Tailscale Serve answers on for this port, or nothing.
tailnet_url() {  # port
  tailscale serve status 2>/dev/null | awk -v to="127.0.0.1:$1" '
    /^https:/ { url = $1 } index($0, to) && url { print url; exit }'
}

share_on_tailnet() {
  [ "$(setting DECKSMITH_SHARE '')" = tailnet ] || return 0
  local port; port="$(setting DECKSMITH_PORT 8811)"
  head_ "Sharing on your Tailscale network"
  if [ -n "$(tailnet_url "$port")" ]; then ok "Already shared"; return 0; fi
  if ! tailscale serve status 2>/dev/null | grep -q 'No serve config'; then
    # `serve` replaces whatever already answers on 443, so it isn't ours to run.
    warn "This machine already shares something with Tailscale Serve, so I left it alone." \
         "See what's there: tailscale serve status"
    return 0
  fi
  tailscale serve --bg "$port" || warn "Tailscale didn't accept that. To try again:" \
    "  sudo tailscale serve --bg $port" \
    "HTTPS certificates must be turned on for your tailnet: https://tailscale.com/kb/1153/enabling-https"
}

finish() {
  local bind port at domain url=""
  bind="$(setting DECKSMITH_BIND 127.0.0.1)"; port="$(setting DECKSMITH_PORT 8811)"
  at=":$port"; if [ "$port" = 80 ]; then at=""; fi
  if [ "$(setting DECKSMITH_SHARE '')" = tailnet ]; then url="$(tailnet_url "$port")"; fi
  head_ "Whetstone is running"
  case ",$(setting COMPOSE_PROFILES '')," in
    *,https,*)
      domain="$(setting DECKSMITH_DOMAIN localhost)"
      say "  Open https://$domain (the first visit can take a minute while the certificate arrives)" ;;
    *)
      case "$bind" in
        127.0.0.1) if [ -n "$url" ]; then say "  Open $url from any device on your Tailscale network"
                   else say "  Open http://localhost$at"; fi ;;
        0.0.0.0)   say "  Open http://localhost$at here, or http://<this machine's address>$at from another device" ;;
        *)         say "  Open http://$bind$at" ;;
      esac ;;
  esac
  say "  The data refreshes itself every night."
  say "  Add a friend:  docker compose run --rm decksmith user add <name>"
  if [ -n "$MISSED" ]; then
    say ""
    warn "These didn't load. Run ./setup.sh again to retry them:"
    printf '%s\n' "${MISSED#?}"
  fi
}

main() {
  cd "$(dirname "${BASH_SOURCE[0]}")"
  case "${1:-}" in
    "") ;;
    --check) ;;
    -h|--help) sed -n '2,5s/^# \{0,1\}//p' setup.sh; return 0 ;;
    *) die "Unknown option: $1" "Usage: ./setup.sh [--check]" ;;
  esac
  run_checks
  if [ "$PROBLEMS" -gt 0 ]; then
    die "$PROBLEMS to fix first. Nothing was changed."
  fi
  if [ "${1:-}" = --check ]; then say ""; say "Ready to install. Run ./setup.sh"; return 0; fi
  configure
  install_
  share_on_tailnet
  finish
}

# Sourced by tests/test_setup_script.py, which calls the functions one by one.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then main "$@"; fi
