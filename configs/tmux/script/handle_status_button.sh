#!/usr/bin/env bash

set -eu

button="${1:-}"
session="${2:-}"
path="${3:-$HOME}"
current_pane="${4:-}"
socket_path="${5:-}"
client_name="${6:-}"
refresh_all_sessions=0
skip_status_refresh=0

clear_buttons_expanded_overrides() {
  tmux list-sessions -F '#S' 2>/dev/null | while IFS= read -r session_name; do
    tmux set-option -qu -t "${session_name}:" @status-buttons-expanded 2>/dev/null || true
  done
}

set_buttons_expanded() {
  value="$1"
  tmux set-option -g @status-buttons-expanded "$value" >/dev/null
  clear_buttons_expanded_overrides
  refresh_all_sessions=1
}

new_livesync_remote_window() {
  local livesync_command shell_command

  if [ -z "$session" ]; then
    tmux display-message "No current session for livesync remote"
    exit 1
  fi

  source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/../wrapper/dispatch.sh"
  livesync_command="$(tma_call default livesync_command)"
  printf -v shell_command 'TMUX_AI_WINDOW_NAME=livesync-headless zsh -ic %q' "$livesync_command"
  tmux new-window -t "${session}:" -n livesync-headless -c "$path" "$shell_command"
}

case "$button" in
  aip_*)
    tmux switch-client -t "%${button#aip_}"
    ;;
  aiw_*)
    tmux switch-client -t "@${button#aiw_}"
    ;;
  sb_l)
    tmux last-window
    ;;
  sb_s)
    tmux choose-window -Z
    ;;
  sb_p70)
    "$HOME/deploy/configs/tmux/script/pane_focus_70.sh" toggle "$current_pane"
    ;;
  sb_more)
    set_buttons_expanded 1
    ;;
  sb_less)
    set_buttons_expanded 0
    ;;
  sb_g)
    tmux run-shell -b "cd '$path' && $HOME/deploy/configs/tmux/ai/tmuxg.sh --create-if-missing -q"
    ;;
  sb_ma)
    if [ -z "$current_pane" ]; then
      tmux display-message "No current pane for auto-switch prepend"
      exit 1
    fi
    tmux run-shell -b "$HOME/deploy/configs/tmux/auto-switch/sequence.sh prepend-current '$current_pane'"
    ;;
  sb_ls)
    new_livesync_remote_window
    ;;
  sb_kp)
    if [ -z "$current_pane" ]; then
      tmux display-message "No current pane to kill"
      exit 1
    fi
    tmux kill-pane -t "$current_pane"
    refresh_all_sessions=1
    ;;
  sb_cq)
    "$HOME/deploy/configs/tmux/ai/new_ai_pane.sh" --prepend-sequence \
      --workdir "$HOME/vaults/livesync-headless" --window-name quick-question \
      --client "$client_name" window '=learn:'
    ;;
  sb_ca)
    tmux run-shell -b "$HOME/deploy/configs/tmux/auto-switch/mode-loop.sh toggle"
    ;;
  sb_a)
    if [ -z "$current_pane" ]; then
      tmux display-message "No current pane for auto-switch"
      exit 1
    fi
    tmux run-shell -b "$HOME/deploy/configs/tmux/auto-switch/switch-next.sh --skip-pane '$current_pane'"
    ;;
  sb_p30)
    if [ -z "$current_pane" ]; then
      tmux display-message "No current pane to snooze"
      exit 1
    fi
    AI_AGENT_STATE_SOURCE=tmux-status-button:snooze-30m \
      "$HOME/deploy/configs/tmux/script/snooze.sh" "$current_pane" 0.5
    ;;
  sb_back)
    if [ -z "$socket_path" ] || [ -z "$client_name" ]; then
      tmux display-message "Missing socket or client for jump-history back"
      exit 1
    fi
    python3 "$HOME/deploy/configs/tmux/script/jump_history.py" --socket "$socket_path" back "$client_name"
    ;;
  sb_fwd)
    if [ -z "$socket_path" ] || [ -z "$client_name" ]; then
      tmux display-message "Missing socket or client for jump-history forward"
      exit 1
    fi
    python3 "$HOME/deploy/configs/tmux/script/jump_history.py" --socket "$socket_path" forward "$client_name"
    ;;
  sb_kc)
    tmux run-shell -b "$HOME/deploy/helper_scripts/bin/c"
    ;;
  sb_nq)
    if [ -z "$current_pane" ]; then
      tmux display-message "No current pane for next-question panel"
      exit 1
    fi
    read -r window_id anchor_pane picker_for < <(
      tmux display-message -p -t "$current_pane" \
        '#{window_id} #{?@status_anchor_pane,#{@status_anchor_pane},#{pane_id}} #{@tma_next_question_picker}'
    )
    if [ -n "$picker_for" ]; then
      tmux kill-pane -t "$current_pane"
    else
      existing_picker="$(
        tmux list-panes -t "$window_id" -F '#{pane_id} #{@tma_next_question_picker}' 2>/dev/null \
          | awk 'NF > 1 { print $1; exit }'
      )"
      if [ -n "$existing_picker" ]; then
        tmux kill-pane -t "$existing_picker"
      else
        tmux list-panes -t "$window_id" -f '#{@tma_next_question_preview}' -F '#{pane_id}' 2>/dev/null \
          | while IFS= read -r prev; do [ -n "$prev" ] && tmux kill-pane -t "$prev" 2>/dev/null || true; done
        nq_args=()
        [ -n "$socket_path" ] && nq_args+=(--socket "$socket_path")
        [ -n "$client_name" ] && nq_args+=(--client "$client_name")
        "$HOME/deploy/configs/tmux/script/open_float_pane.sh" --skip-jump-history --size 96x26 \
          "$anchor_pane" python3 -S "$HOME/deploy/configs/tmux/script/next_question_panel.py" "${nq_args[@]}" "$anchor_pane"
      fi
    fi
    skip_status_refresh=1
    ;;
  *)
    tmux display-message "Unknown status button: ${button}"
    ;;
esac

if [ "$skip_status_refresh" -eq 1 ]; then
  exit 0
fi

if [ "$refresh_all_sessions" -eq 1 ]; then
  tmux list-sessions -F '#S' 2>/dev/null | while IFS= read -r session_name; do
    "$HOME/deploy/configs/tmux/script/refresh_status_lines.sh" "$session_name"
  done
elif [ -n "$session" ]; then
  "$HOME/deploy/configs/tmux/script/refresh_status_lines.sh" "$session"
fi
