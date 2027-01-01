#!/usr/bin/env bash
# Asks for one secret with hidden input and saves it for the setup, so it never
# goes into a chat, a command line or the shell history.
#   stick/secret.sh tailscale      ~/.config/t3os/secrets/tailscale (mode 600)
# Run it in a terminal. macOS opens one with zsh, so this needs its own bash.
set -euo pipefail
name=${1:?usage: secret.sh <wifi|tailscale|claude|...>}
# In the C locale, because a-z has no i in Turkish.
(LC_ALL=C; [[ $name =~ ^[a-z0-9-]+$ ]]) || { echo "secret: use a short name such as wifi" >&2; exit 2; }
dir=${T3OS_HOME:-$HOME/.config/t3os}/secrets
umask 077
mkdir -p "$dir"
rm -f "$dir/$name" # the agent waits for this file, so an old one must not look like the answer
if [[ $name == t3-email ]]; then
  # Whoever owns this address can approve the PC and control it, so catch typing mistakes.
  IFS= read -rs -p "Type the email of your T3 account and press Return. It stays hidden: " value
  echo
  IFS= read -rs -p "Type it again: " again
  echo
  [[ $value == "$again" ]] || { echo "The two are not the same. Nothing saved. Run this again." >&2; exit 1; }
  [[ $value =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]] ||
    { echo "This is not an email address. Nothing saved. Run this again." >&2; exit 1; }
else
  if [[ $name == claude && -t 0 ]]; then
    # `claude setup-token` breaks its token into lines when the window is narrow. So ask the
    # terminal to mark where a paste starts and ends. Else the first line counts as the whole
    # token, and the shell gets the rest as a command. Without stty, what arrives between
    # two reads would show.
    tty=$(stty -g)
    trap 'printf "\e[?2004l" >&2; stty "$tty"' EXIT
    stty -echo
    printf '\e[?2004h' >&2
  fi
  IFS= read -rs -p "Paste the $name secret and press Return. It stays hidden: " value
  if [[ $name == claude ]]; then
    start=$'\e[200~' end=$'\e[201~'
    # One paste can end and another start on the same line.
    while [[ ${value##*"$end"} == *"$start"* ]]; do
      IFS= read -rs more || { echo "The paste was cut off. Nothing saved. Run this again." >&2; exit 1; }
      value+=$more
    done
    value=${value//[[:space:]]/}
    # A new token replaces the previous input. Two separately pasted halves still belong together.
    prefix=sk-ant-
    if [[ $value == *"$start$prefix"* ]]; then
      value=$prefix${value##*"$start$prefix"}
    fi
    value=${value//"$start"/}
    value=${value//"$end"/}
  fi
  echo
fi
[[ -n $value ]] || { echo "Nothing saved." >&2; exit 1; }
printf %s "$value" >"$dir/$name"
echo "Saved. You can close this window."
