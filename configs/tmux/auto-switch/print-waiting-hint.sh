#!/usr/bin/env bash
# Print the next eligible pane's glyph on stdout, coloured by its prediction status.
set -euo pipefail

ranked="$(tmux show-option -gqv @auto_switch_ranked_panes 2>/dev/null || true)"
[ -n "$ranked" ] || exit 0

current_pane="${1:-$(tmux display-message -p '#{pane_id}' 2>/dev/null || true)}"
[ -n "$current_pane" ] || exit 0

pane_rows="$(tmux list-panes -a -F '#{pane_id}|#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_unread}|#{@ai_agent_pending}|#{@ai_agent_done}|#{@ai_agent_woke}|#{?#{==:#{@tma_next_question_enabled},on},#{@tma_next_question_status},}' 2>/dev/null || true)"

lookup_pane_state() {
  local wanted="$1" pane running background unread pending done woke next_question_status

  while IFS='|' read -r pane running background unread pending done woke next_question_status; do
    [ "$pane" = "$wanted" ] || continue
    printf '%s|%s|%s|%s|%s|%s|%s\n' "$running" "$background" "$unread" "$pending" "$done" "$woke" "$next_question_status"
    return 0
  done <<< "$pane_rows"

  return 1
}

state_symbol() {
  local running="$1" background="$2" unread="$3" pending="$4" woke="${5:-}"

  if [ -n "$pending" ]; then
    printf '⏸'
  elif [ "$background" = "1" ] && [ "$unread" = "1" ]; then
    printf '◓'
  elif [ "$background" = "1" ]; then
    printf '◒'
  elif [ "$running" = "1" ]; then
    printf '●'
  elif [ "$unread" = "1" ] && [ "$woke" = "1" ]; then
    printf '☀'
  elif [ "$unread" = "1" ]; then
    printf '◉'
  else
    printf '○'
  fi
}

for candidate in $ranked; do
  [ "$candidate" != "$current_pane" ] || continue
  row="$(lookup_pane_state "$candidate" || true)"
  [ -n "$row" ] || continue
  IFS='|' read -r running background unread pending done woke next_question_status <<< "$row"
  if [ "$running" != "1" ] \
    && { [ "$background" != "1" ] || [ "$unread" = "1" ]; } \
    && [ -z "$pending" ] \
    && [ -z "$done" ]; then
    case "$next_question_status" in
      ready) colour=colour82 ;;
      working) colour=colour220 ;;
      *) colour=colour201 ;;
    esac
    printf ' #[fg=%s]%s' "$colour" "$(state_symbol "$running" "$background" "$unread" "$pending" "$woke")"
    break
  fi
done
