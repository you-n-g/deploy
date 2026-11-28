#!/usr/bin/env bash

set -eu

# Bash 5.2+ can treat & in parameter-substitution replacements as the matched
# text. Older Bash versions do not have this option. Keep the historical
# replacement semantics on every platform because tmux formats contain &&.
if shopt -q patsub_replacement 2>/dev/null; then
  shopt -u patsub_replacement
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# Wait for TPM/theme plugins to finish populating status-right first.
sleep 1

# Gruvbox's colour237 inactive border blends into its background. Keep inactive
# pane edges visible in mid-grey and make the active pane unmistakably warm.
tmux set-option -g pane-border-style 'fg=colour244'
tmux set-option -g pane-active-border-style 'fg=colour214,bold'

mount_path="$(tmux show-options -gqv @disk-usage-path 2>/dev/null || true)"
if [ -z "$mount_path" ]; then
  if [ "$(uname)" = "Darwin" ]; then
    mount_path="/System/Volumes/Data"
  else
    mount_path="/"
  fi
fi

display_path="$(printf '%s' "${mount_path}" | awk -F'/' '{
  if (NF <= 2) { print $0; next }
  r = ""
  for (i = 2; i < NF; i++) r = r "/" substr($i, 1, 1)
  print r "/" $NF
}')"

theme="$(tmux show-options -gqv @tmux-gruvbox 2>/dev/null || true)"
if [ -z "$theme" ]; then
  theme="dark"
fi

status_length="$(tmux show-options -gqv status-right-length 2>/dev/null || true)"
case "$status_length" in
  ''|*[!0-9]*)
    status_length=100
    ;;
esac

if [ "$status_length" -lt 158 ]; then
  tmux set-option -g status-right-length 158
fi

# The session segment mirrors tmux-gruvbox-{light,dark}.conf's status-left; the
# AI group is prepended to it below.
case "$theme" in
  light)
    status_right='#[bg=colour243,fg=colour237,nobold,noitalics,nounderscore]#[bg=colour237,fg=colour255] #h '
    session_segment='#[bg=colour243,fg=colour255] #S #[bg=colour252,fg=colour243,nobold,noitalics,nounderscore]'
    ;;
  *)
    status_right='#[bg=colour239,fg=colour248,nobold,noitalics,nounderscore]#[bg=colour248,fg=colour237] #h '
    session_segment='#[bg=colour241,fg=colour248] #S #[bg=colour237,fg=colour241,nobold,noitalics,nounderscore]'
    ;;
esac

decorate_window_status() {
  option_name="$1"
  # The window name keeps name_fg unless the pane is the next auto-switch target
  # or the window is zoomed (zoom_fg); colour223 / colour213 are for the normal
  # window background, colour239 / colour90 for the current window's.
  name_fg="$2"
  zoom_fg="$3"
  # The state symbol of a window a TMA agent made is cyan. On the current
  # window's orange cyan barely shows, so there it sits on a dark cell:
  # tma_style turns that on, tma_reset restores the window's own colours.
  # Both are #[...] runs of one attribute each: a comma inside #[] would end
  # the #{?...} branch they sit in.
  tma_style="$4"
  tma_reset="$5"
  option_value="$(tmux show-options -gqv "$option_name")"
  # This script can run once from tmux.conf and again after TPM finishes.  Do
  # not decorate the result of an earlier run: replacing its embedded #W again
  # recursively expands the format and eventually makes every name green.
  if [[ "$option_value" == *'@auto_switch_next_pane'* ]]; then
    return 0
  fi
  styled_index='#{?#{m/r:(^| )#{pane_id}( |$),#{@auto_switch_ranked_panes}},#[bold]#[underscore]#I#[nobold]#[nounderscore],#I}'
  has_ai_state='#{||:#{!=:#{@ai_agent_running},},#{||:#{!=:#{@ai_agent_background},},#{||:#{!=:#{@ai_agent_unread},},#{||:#{!=:#{@ai_agent_pending},},#{||:#{!=:#{@ai_agent_done},},#{!=:#{@ai_agent_attribute},}}}}}}'
  state_symbol="#{?#{!=:#{@ai_agent_pending},},⏸,#{?#{==:#{@ai_agent_background},1},#{?#{==:#{@ai_agent_unread},1},◓,◒},#{?#{==:#{@ai_agent_running},1},●,#{?#{==:#{@ai_agent_done},1},✓,#{?#{==:#{@ai_agent_unread},1},#{?#{==:#{@ai_agent_woke},1},☀,◉},○}}}}}"
  # A window a TMA agent made (@tma_created, mark_tma_window.sh) has its
  # symbol in tma_fg, so it reads as the agents' own and is safe to close.
  state_suffix="#{?${has_ai_state},#{?@tma_created,${tma_style}#[bold]${state_symbol}${tma_reset}#[nobold],${state_symbol}},}"
  option_value="${option_value// #I / ${styled_index} ${state_suffix}}"
  # The next auto-switch target's name turns green; a zoomed window's name is
  # bold magenta (zoom_fg, picked per background), so a pane hiding the rest
  # of its window is hard to miss; every other name keeps the theme fg. Green
  # wins when both apply. @auto_switch_next_pane is refreshed by
  # refresh-next-pane.sh.
  is_next='#{&&:#{!=:#{@auto_switch_next_pane},},#{==:#{pane_id},#{@auto_switch_next_pane}}}'
  styled_name="#{?${is_next},#[fg=green],#{?window_zoomed_flag,#[fg=${zoom_fg}]#[bold],}}#W#{?#{||:${is_next},#{window_zoomed_flag}},#[fg=${name_fg}]#[nobold],}"
  option_value="${option_value//#W/${styled_name}}"
  tmux set-option -g "$option_name" "$option_value"
}

decorate_window_status window-status-format colour223 colour213 '#[fg=colour45]' '#[fg=colour223]'
decorate_window_status window-status-current-format colour239 colour90 '#[fg=colour45]#[bg=colour237]' '#[fg=colour239]#[bg=colour214]'

status_right="${status_right}#[fg=green]#(${SCRIPT_DIR}/print_resource_status.sh)#[default]"
status_right="${status_right} #[fg=yellow]#(df -h ${mount_path} 2>/dev/null | awk 'NR==2 {print \"${display_path} \" \$5 \" \" \$4}')#[default]"
status_right="${status_right}"'#{E:@pomodoro-status-segment}'
tmux set-option -g status-right "$status_right"

global_status="#[fg=cyan]#(${SCRIPT_DIR}/print_ai_status.sh)#[default]"
lm_segment="#{?@lm_progress, #(${SCRIPT_DIR}/print_lm_progress.sh),}"

# The next eligible pane and navigation positions are relative to this view.
# Transient floating panes set @status_anchor_pane to the underlying pane so
# opening a float hits tmux's warm #(...) cache instead of spawning status jobs
# for a short-lived pane id.
status_pane_id='#{?@status_anchor_pane,#{q:@status_anchor_pane},#{q:pane_id}}'
waiting_hint="#(${SCRIPT_DIR}/../auto-switch/print-waiting-hint.sh ${status_pane_id})#[default]"
history_segment='#{?#{E:@jump-history-status}, #[norange]#{E:@jump-history-waiting}#{E:@jump-history-status}#[nobold]#[default],}'
moon="#{?@auto_switch_mode_token, #[fg=green]#(${SCRIPT_DIR}/../auto-switch/print-activity-moon.py)#[default],}"

# The hint finishes the navigation group with the rank, then prints the pane's
# task label and pending reason.
next_question_on='#[fg=colour110]?'
next_question_idle="#{?#{==:#{@tma_next_question_status},working},#[fg=colour220]…,#{?#{==:#{@tma_next_question_status},ready},#[fg=colour82]?,#{?#{==:#{@tma_next_question_status},error},#[fg=colour203]!,${next_question_on}}}}"
next_question_badge="#{?#{&&:#{==:#{@tma_next_question_enabled},on},#{!=:#{@ai_agent_running},}}, #[range=user|sb_nq]#{?#{==:#{@ai_agent_running},0},${next_question_idle},${next_question_on}}#[norange],}"
pane_status="#[fg=colour203]#(${SCRIPT_DIR}/print_current_window_hint.sh ${status_pane_id})#{?@ai_agent_muted, 🔇,}${next_question_badge}#[default]"
bond_button='#{?@bond_pane,#[range=user|menu_B]#[bg=colour103]#[fg=colour233]⇔#[norange default],}'
tmux set-option -g status-left "${global_status}${lm_segment}${waiting_hint}${history_segment}${moon}${pane_status}${bond_button} ${session_segment}"

status_left_length="$(tmux show-options -gqv status-left-length 2>/dev/null || true)"
case "$status_left_length" in
  ''|*[!0-9]*)
    status_left_length=0
    ;;
esac
if [ "$status_left_length" -lt 120 ]; then
  tmux set-option -g status-left-length 120
fi
