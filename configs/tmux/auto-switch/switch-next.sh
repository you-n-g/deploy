#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat >&2 <<'USAGE'
Usage:
  switch-next.sh [--skip-pane TARGET | --kill-pane TARGET]

Read a ranked pane list from a tmux global option, switch the user's tmux
client(s) to the first currently usable pane (AI or ordinary).
--kill-pane removes a TMA pane from the sequence and closes it after switching.

The pane it lands on is recorded in @auto_switch_target (unset when no pane is
usable), so a caller without a tmux client -- the cc-auto-switch skill routing
replies from a chat -- knows where it went.

The ranked list option is whitespace-separated pane ids. Default:
  @auto_switch_ranked_panes
USAGE
}

ranked_option="@auto_switch_ranked_panes"
skip_pane_target=""
kill_pane_target=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-pane)
      skip_pane_target="${2:?--skip-pane requires a tmux pane target}"
      shift 2
      ;;
    --kill-pane)
      kill_pane_target="${2:?--kill-pane requires a tmux pane target}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage
      exit 2
      ;;
  esac
done

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
kill_pane_id=""
skip_pane_id=""
if [[ -n "$kill_pane_target" ]]; then
  if [[ -n "$skip_pane_target" ]]; then
    echo "auto-switch: choose either --skip-pane or --kill-pane" >&2
    exit 2
  fi
  source "$script_dir/../ai/lib.sh"
  read -r kill_pane_id pane_pid < <(
    tmux display-message -p -t "$kill_pane_target" '#{pane_id} #{pane_pid}'
  )
  if [[ -z "$kill_pane_id" ]] || ! _has_ai_proc "$pane_pid"; then
    tmux display-message "auto-switch: $kill_pane_target 没有 TMA 进程"
    exit 1
  fi
  "$script_dir/sequence.sh" remove-current "$kill_pane_id"
  skip_pane_id="$kill_pane_id"
fi

ranked="$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)"
if [[ -n "$ranked" && -n "$skip_pane_target" ]]; then
  skip_pane_id="$(tmux display-message -p -t "$skip_pane_target" '#{pane_id}' 2>/dev/null)" \
    || { echo "auto-switch: failed to resolve skip pane $skip_pane_target" >&2; exit 1; }
fi

pane_rows="$(tmux list-panes -a -F '#{pane_id}|#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_pending}|#{@ai_agent_done}|#{session_name}|#{window_id}|#{@ai_agent_unread}' 2>/dev/null || true)"

lookup_pane_row() {
  local wanted="$1" pane running background pending done session window_id unread

  while IFS='|' read -r pane running background pending done session window_id unread; do
    [[ "$pane" == "$wanted" ]] || continue
    printf '%s|%s|%s|%s|%s|%s|%s\n' "$running" "$background" "$pending" "$done" "$session" "$window_id" "$unread"
    return 0
  done <<< "$pane_rows"

  return 1
}

target=""
target_session=""
target_window_id=""
for candidate in $ranked; do
  [[ -n "$skip_pane_id" && "$candidate" == "$skip_pane_id" ]] && continue
  row="$(lookup_pane_row "$candidate" || true)"
  [[ -n "$row" ]] || continue
  IFS='|' read -r running background pending done session window_id unread <<< "$row"
  # A pane marked done has nothing left that needs the user.
  if [[ "$running" != "1" \
    && ( "$background" != "1" || "$unread" == "1" ) \
    && -z "$pending" \
    && -z "$done" ]]; then
    target="$candidate"
    target_session="$session"
    target_window_id="$window_id"
    break
  fi
done

if [[ -z "$target" ]]; then
  tmux set-option -guq @auto_switch_target
  if [[ -z "$ranked" ]]; then
    tmux display-message "auto-switch: no ranked panes in $ranked_option"
  else
    tmux display-message "auto-switch: no usable pane in ranked list"
  fi
else
  tmux set-option -gq @auto_switch_target "$target"

  while IFS=$'\t' read -r client readonly control_mode; do
    [[ -n "$client" ]] || continue
    [[ "$readonly" == "1" || "$control_mode" == "1" ]] && continue
    if ! tmux switch-client -c "$client" -t "$target_session:" 2>/dev/null; then
      tmux switch-client -t "$target_session:"
    fi
  done < <(tmux list-clients -F '#{client_name}	#{client_readonly}	#{client_control_mode}')

  tmux select-window -t "$target_window_id"
  tmux select-pane -t "$target"
fi

# Switch first so closing the last pane in a session does not detach its clients.
if [[ -n "$kill_pane_id" ]]; then
  tmux kill-pane -t "$kill_pane_id"
  exit 0
fi

# Smooth-switch preview: float the pane we came from over the one we landed on
# for a couple of seconds, refreshed live, then it self-closes. Uses new-pane -d
# (a floating pane) rather than display-popup so keyboard focus stays on the
# target -- a popup is modal and would lock the keyboard for those seconds.
# Only when a real switch happened (a skip pane, differing from target, alive)
# to another window: a pane left behind in the same window is still on screen
# (a split, or a floating pane over it), so a preview would only cover it.
if [[ -n "$target" && -n "$skip_pane_id" && "$skip_pane_id" != "$target" ]] \
  && skip_window_id="$(tmux display-message -p -t "$skip_pane_id" '#{window_id}' 2>/dev/null)" \
  && [[ "$skip_window_id" != "$target_window_id" ]]; then
  # A rapid re-switch would otherwise stack previews; drop any still floating.
  while IFS= read -r stale; do
    [[ -n "$stale" ]] && tmux kill-pane -t "$stale" 2>/dev/null || true
  done < <(tmux list-panes -a -F '#{pane_id} #{@auto_switch_preview}' | awk '$2=="1"{print $1}')
  # Size (-x/-y) and position (-X/-Y) are both set at creation, so it lands in a
  # fixed spot: floating panes otherwise cascade their position per window with
  # no way to move them afterwards. Pinned to the top-right. Width follows
  # @auto_switch_preview_width (conf-tma): unset / "full" is the previewed
  # pane's own width, so its lines show whole instead of clipped; a number is
  # that percent of the window. Height follows @auto_switch_preview_height
  # (conf-tma): unset is 25%, otherwise 1-100% of the window. Both are capped
  # to the window, leaving room for the border.
  win_w="$(tmux display-message -p -t "$target" '#{window_width}' 2>/dev/null || echo 0)"
  win_h="$(tmux display-message -p -t "$target" '#{window_height}' 2>/dev/null || echo 0)"
  src_w="$(tmux display-message -p -t "$skip_pane_id" '#{pane_width}' 2>/dev/null || echo 0)"
  width_setting="$(tmux show-option -gqv @auto_switch_preview_width)"
  case "$width_setting" in
    ''|full) want_w="$src_w" ;;
    *[!0-9]*) tmux display-message "auto-switch: @auto_switch_preview_width must be full or a percent, got '$width_setting'"; exit 1 ;;
    *) want_w=$(( win_w * width_setting / 100 )) ;;
  esac
  height_setting="$(tmux show-option -gqv @auto_switch_preview_height)"
  case "$height_setting" in
    '') height_setting=25 ;;
    *[!0-9]*) tmux display-message "auto-switch: @auto_switch_preview_height must be a percent (1-100), got '$height_setting'"; exit 1 ;;
  esac
  if (( height_setting < 1 || height_setting > 100 )); then
    tmux display-message "auto-switch: @auto_switch_preview_height must be between 1 and 100, got '$height_setting'"
    exit 1
  fi
  if (( win_w > 0 && win_h > 0 && src_w > 0 )); then
    pw=$(( want_w < win_w - 2 ? want_w : win_w - 2 ))
    want_h=$(( win_h * height_setting / 100 ))
    (( want_h < 4 )) && want_h=4
    ph=$(( want_h < win_h - 2 ? want_h : win_h - 2 ))
    px=$(( win_w - pw - 1 )); py=1
    # Name the previewed pane on its first line: a border title would need the
    # window-wide pane-border-status, which re-lays out every pane under it.
    title="$(tmux display-message -p -t "$skip_pane_id" \
      '↩ 上一个  #{session_name}:#{window_index}.#{pane_index}  #{window_name}')"
    # -k: any keystroke closes it early (and still reaches the pane).
    printf -v preview_cmd '%q ' "$script_dir/../script/preview-pane.sh" -k "$skip_pane_id" 4 "$title"
    # --skip-if-zoomed: no preview over a zoomed window (fp stays empty).
    fp="$("$script_dir/../script/new_float_pane.sh" --skip-if-zoomed "$target" \
      -d -x "$pw" -y "$ph" -X "$px" -Y "$py" "$preview_cmd" 2>/dev/null || true)"
    # A cyan border (the global one is grey) sets the preview apart from the
    # panes it floats over.
    [[ -n "$fp" ]] && tmux set-option -p -t "$fp" @auto_switch_preview 1 \; \
      set-option -p -t "$fp" pane-border-style 'fg=colour45,bold' 2>/dev/null || true
  fi
fi
