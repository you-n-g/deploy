#!/usr/bin/env bash

set -eu

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
# shellcheck source=ai_label.sh
source "$SCRIPT_DIR/ai_label.sh"

current_pane="${1:-$(tmux display-message -p '#{pane_id}' 2>/dev/null || true)}"
[ -n "$current_pane" ] || exit 0
current_window="$(tmux display-message -p -t "$current_pane" '#{window_id}' 2>/dev/null || true)"
[ -n "$current_window" ] || exit 0

hint=""
rank_label=""

ranked="$(tmux show-options -gqv @auto_switch_ranked_panes 2>/dev/null || true)"
total=0
ranked_panes=""
ranked_ranks=""
for candidate in $ranked; do
  tmux display-message -p -t "$candidate" '#{pane_id}' >/dev/null 2>&1 || continue
  total=$((total + 1))
  case " $ranked_panes " in
    *" $candidate "*) ;;
    *)
      ranked_panes="${ranked_panes:+$ranked_panes }$candidate"
      ranked_ranks="${ranked_ranks:+$ranked_ranks }$total"
      ;;
  esac
done

pane_rank() {
  local wanted="$1" pane rank
  set -- $ranked_panes
  for rank in $ranked_ranks; do
    pane="${1:-}"
    shift || true
    [ "$pane" = "$wanted" ] || continue
    printf '%s\n' "$rank"
    return 0
  done
  return 1
}

ai_pane=""
fallback_pane=""
while IFS='|' read -r pane attribute running background unread pending; do
  [ -n "$pane" ] || continue
  current_rank="$(pane_rank "$pane" 2>/dev/null || true)"
  has_ai_signal=0
  if [ -n "$attribute$running$background$unread$pending$current_rank" ]; then
    has_ai_signal=1
  fi
  if [ "$pane" = "$current_pane" ] && [ "$has_ai_signal" = "1" ]; then
    ai_pane="$pane"
    hint="$attribute"
    break
  fi
  if [ -z "$fallback_pane" ] && [ "$has_ai_signal" = "1" ]; then
    fallback_pane="$pane"
    fallback_hint="$attribute"
  fi
done < <(tmux list-panes -t "$current_window" -F '#{pane_id}|#{@ai_agent_attribute}|#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_unread}|#{@ai_agent_pending}' 2>/dev/null)
if [ -z "$ai_pane" ] && [ -n "$fallback_pane" ]; then
  ai_pane="$fallback_pane"
  hint="${fallback_hint:-}"
fi

ai_pane_rank="$(pane_rank "$ai_pane" 2>/dev/null || true)"
if [ -n "$ai_pane" ] && [ -n "$ai_pane_rank" ]; then
  rank_label="${ai_pane_rank}/${total}"
fi
pending="$(tmux show -pv -t "$current_pane" @ai_agent_pending 2>/dev/null || true)"

clean_hint="$(printf '%s' "$hint" | strip_tmux_format)"
if [ -n "$rank_label" ]; then
  printf ' #[fg=colour124,bold]%s#[nobold,fg=colour203]' "$rank_label"
fi
if [ -n "$clean_hint" ]; then
  printf ' '
  if [ -n "$rank_label" ]; then
    printf '#[fg=colour124,bold,underscore]'
  fi
  ai_display_prefix "$clean_hint" 10
  if [ -n "$rank_label" ]; then
    printf '#[nobold,nounderscore,fg=colour203]'
  fi
fi

if [ -n "$pending" ]; then
  printf '#[fg=colour201,bold] ⏸#[nobold]'
  # "/" is the placeholder for "pending, no reason given"; anything else is a
  # real reason, shown in the pending symbol's colour right after it.
  if [ "$pending" != "/" ]; then
    clean_pending="$(printf '%s' "$pending" | strip_tmux_format)"
    if [ -n "$clean_pending" ]; then
      printf ' '
      ai_display_prefix "$clean_pending" 20
    fi
  fi
  printf '#[fg=colour203]'
fi
