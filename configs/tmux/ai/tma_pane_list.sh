#!/usr/bin/env bash
# Render the live TMA pane list or refresh its snapshot in a handoff.
#   tma_pane_list.sh                 # print the Markdown table
#   tma_pane_list.sh --update DOC    # rewrite the TMA-PANES block in DOC
#   tma_pane_list.sh --check DOC     # exit 1 when DOC is stale
#
# DOC must contain the marker pair:
#   <!-- TMA-PANES:BEGIN ... -->  ...  <!-- TMA-PANES:END -->
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib.sh"

render() {
  command -v tmux >/dev/null || { echo "tmux not found" >&2; return 1; }

  local rows pane location window cwd pid result backend session state name
  local separator=$'\x1f'
  local -a records=() backends=() pane_ids=()
  local running=0

  rows="$(tmux list-panes -a -F "#{pane_id}${separator}#{session_name}:#{window_index}.#{pane_index}${separator}#{window_name}${separator}#{pane_current_path}${separator}#{pane_pid}" |
    sort -t"$separator" -k2,2 -k1,1)"

  # TMA names (session title, else window name) come from the shared wrapper so
  # the list shows the same name the AI picker does.
  local -A names=()
  while IFS="$separator" read -r pane _rest; do
    [[ -n "$pane" ]] && pane_ids+=("$pane")
  done <<<"$rows"
  if ((${#pane_ids[@]})); then
    local pane_names
    pane_names="$(tma_call default session_names "${pane_ids[@]}")" || return
    while IFS=$'\t' read -r pane name; do
      [[ -n "$pane" ]] && names[$pane]="$name"
    done <<<"$pane_names"
  fi

  while IFS="$separator" read -r pane location window cwd pid; do
    [[ -n "$pane" ]] || continue
    result="$(_find_ai_pid "$pid" 2>/dev/null)" || continue
    _ai_pid_under_service "${result%% *}" "$pid" && continue
    backend="${result##* }"
    session="$(tma_call "$backend" session_id "${result%% *}" "$pane" 2>/dev/null)" || session="(未生成：先发一条消息)"
    state="$(_pane_state "$pane")"
    name="${names[$pane]:-$window}"
    records+=("$pane$separator$location$separator$window$separator$name$separator$cwd$separator$backend$separator$session$separator$state")
    backends+=("$backend")
    [[ "$state" == *running* ]] && running=$((running + 1))
  done <<<"$rows"

  if ((${#records[@]})); then
    local summary="" b n
    for b in $(printf '%s\n' "${backends[@]}" | sort -u); do
      n=$(printf '%s\n' "${backends[@]}" | grep -cx -- "$b")
      summary+="${b} ${n} · "
    done
    printf '**共 %d 个 TMA**：%s；其中 running %d\n\n' "${#records[@]}" "${summary% · }" "$running"
  else
    printf '**共 0 个 TMA**\n\n'
  fi

  printf '| pane | 位置 | 窗口 | 名称 | 目录 | 后端 | session id | 状态 |\n'
  printf '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
  for record in "${records[@]}"; do
    IFS="$separator" read -r pane location window name cwd backend session state <<<"$record"
    printf '| `%s` | %s | %s | %s | `%s` | %s | `%s` | %s |\n' \
      "$pane" "${location//|/\\|}" "${window//|/\\|}" "${name//|/\\|}" "${cwd//|/\\|}" \
      "$backend" "$session" "$state"
  done
}

_pane_state() {
  local pane="$1" running background unread pending
  IFS='|' read -r running background unread pending < <(tmux display-message -p -t "$pane" \
    '#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_unread}|#{@ai_agent_pending}')
  local out=""
  [[ "$running" == 1 ]] && out+="running "
  [[ "$background" == 1 ]] && out+="background "
  [[ "$pending" == 1 ]] && out+="pending "
  [[ "$unread" == 1 ]] && out+="unread "
  [[ -n "$out" ]] || out="idle"
  printf '%s' "${out% }"
}

case "${1:-}" in
  ""|--markdown) render ;;
  --update|--check)
    doc="$(realpath -e -- "${2:?usage: tma_pane_list.sh $1 DOC}")"
    if [[ -z "${TMA_HANDOFF_LOCK_FD:-}" ]]; then
      exec {lock}<"$(dirname -- "$doc")"
      flock -w 10 "$lock"
    fi
    summary="$(render)"
    printf '%s\n' "$summary" | python3 "$SCRIPT_DIR/tma_handoff.py" "${1#--}" "$doc" ;;
  -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) echo "unknown argument: $1" >&2; exit 2 ;;
esac
