#!/usr/bin/env bash

set -eu

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/../ai/lib.sh"
source "$SCRIPT_DIR/ai_label.sh"

remaining_width="${1:?usage: print_ai_window_summary.sh CLIENT_WIDTH CURRENT_PANE}"
current_pane="${2:?usage: print_ai_window_summary.sh CLIENT_WIDTH CURRENT_PANE}"

max_items="$(tmux show-options -gqv @status-ai-window-summary-count 2>/dev/null || true)"
case "$max_items" in
  ''|*[!0-9]*)
    max_items=6
    ;;
esac

if ! rows="$(_ai_pane_rows -a)"; then
  exit 0
fi
[ -n "$rows" ] || exit 0
rows="$(printf '%s\n' "$rows" |
  _tmuxg_filter_orchestrator_rows |
  _tmuxg_filter_blacklisted_session_rows)"
[ -n "$rows" ] || exit 0

current_is_ai=0
while IFS=$'\t' read -r _last_visit _pane_target _window_name pane_id _rest; do
  if [ "$pane_id" = "$current_pane" ]; then
    current_is_ai=1
    break
  fi
done <<< "$rows"

count=0
while IFS=$'\t' read -r _last_visit pane_target window_name pane_id _pane_pid _activity_epoch unread running background pending _pane_path attribute; do
  [ -n "$pane_target" ] || continue
  [ "$pane_id" != "$current_pane" ] || continue

  count=$((count + 1))
  [ "$count" -le "$max_items" ] || break

  session_name="${pane_target%:*}"
  range_id="aip_${pane_id#%}"

  clean_attribute="$(printf '%s' "$attribute" | strip_tmux_format)"
  label="$(compact_ai_label "$session_name" "$window_name" "$clean_attribute")"

  if [ $(((count + current_is_ai) % 2)) -eq 0 ]; then
    normal_bg='colour24'
    running_bg='colour153'
  else
    normal_bg='colour52'
    running_bg='colour217'
  fi

  if [ "$background" = "1" ]; then
    bg="$running_bg"
    fg='colour244'
  elif [ "$running" = "1" ]; then
    bg="$running_bg"
    fg='colour235'
  else
    bg="$normal_bg"
    fg='colour255'
  fi
  if [ -n "$pending" ] && [ "$pending" != "0" ]; then
    if [ "$running" = "1" ]; then
      fg='colour238'
    else
      fg='colour250'
    fi
  fi
  if [ -n "$pending" ] && [ "$pending" != "0" ]; then
    label="⏸${label}"
  elif [ "$background" = "1" ] && [ "$unread" = "1" ]; then
    label="◓${label}"
  elif [ "$background" = "1" ]; then
    label="◒${label}"
  fi

  # A right-aligned tmux segment loses its left edge on overflow. Fit complete
  # labels in recency order here so the newest ones keep their place.
  literal_label="${label//#/##}"
  literal_label="${literal_label//\}/#\}}"
  label_width="$(tmux display-message -p "#{w;l:${literal_label}}")"
  [ "$label_width" -le "$remaining_width" ] || break
  remaining_width=$((remaining_width - label_width))

  printf '#[range=user|%s]#[bg=%s,fg=%s]%s%s%s#[norange default]' \
    "$range_id" "$bg" "$fg" \
    "$(if [ "$unread" = "1" ]; then printf '#[bold,underscore]'; fi)" \
    "$label" \
    "$(if [ "$unread" = "1" ]; then printf '#[nobold,nounderscore]'; fi)"
done <<< "$rows"
