#!/usr/bin/env bash
# Offer the installed alternatives on the invoking tmux client.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib.sh"
action="$1" client="$2" pane="$3"

if [[ "$action" == apply ]]; then
  unset TMUX_PANE
  backend="$4"
  shift 4
  status=0
  output="$("$SCRIPT_DIR/switch_backend.sh" --apply "$@" "$pane" "$backend" 2>&1)" || status=$?
  tmux display-message -c "$client" -- "${output##*$'\n'}"
  exit "$status"
fi

pid="$(tmux display-message -p -t "$pane" '#{pane_pid}')"
if ! process="$(_find_ai_pid "$pid")" || _ai_pid_under_service "${process%% *}" "$pid"; then
  tmux display-message -c "$client" '当前 pane 没有 TMA'
  exit 0
fi
current="${process##* }"
options=()
mode=""
if ! tma_call "$current" session_id "${process%% *}" "$pane" >/dev/null 2>&1; then
  options+=(--fresh)
  mode=" · 当前会话 ID 不可用，将启动新会话"
fi
items=()
while IFS= read -r backend; do
  [[ "$backend" != "$current" ]] && tma_call "$backend" installed || continue
  key=$((${#items[@]} / 3 + 1))
  printf -v command '%q ' "$SCRIPT_DIR/switch_backend_menu.sh" apply "$client" "$pane" "$backend" "${options[@]}"
  items+=("  $backend" "$key" "run-shell -b \"$command\"")
done < <(tma_backends)
if ((${#items[@]} == 0)); then
  tmux display-message -c "$client" '没有安装其他 TMA 后端'
  exit 0
fi
tmux display-menu -M -c "$client" -t "$pane" -T "#[align=centre] 切换 TMA 后端（当前 $current$mode） " \
  -x C -y C -- "${items[@]}"
