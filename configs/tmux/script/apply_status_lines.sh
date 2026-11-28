#!/usr/bin/env bash

set -eu

tmux set-option -g @status-window-second-line-reserve auto
tmux set-option -g @status-non-window-fixed-right-width 62
tmux set-option -g @status-ai-window-summary-count 6
if [ -z "$(tmux show-options -gqv @tmuxg-show-orchestrator 2>/dev/null)" ]; then
  tmux set-option -g @tmuxg-show-orchestrator 1
fi
if [ -z "$(tmux show-options -gqv @status-buttons-expanded 2>/dev/null)" ]; then
  tmux set-option -g @status-buttons-expanded 0
fi
tmux list-sessions -F '#S' 2>/dev/null | while IFS= read -r session_name; do
  tmux set-option -qu -t "${session_name}:" @status-buttons-expanded 2>/dev/null || true
done
tmux set-option -g window-status-separator ''

button_light='colour244'
button_dark='colour242'
button_fg='colour235'
window_bg_even='colour214'
window_fg_even='colour235'
window_bg_odd='colour220'
window_fg_odd='colour235'
window_active_bg='colour196'
window_active_fg='colour231'
pending_badge="#{?#{!=:#{@ai_agent_pending},},#[nounderscore]#[fg=colour201]#[bold] ⏸#[nobold]#[underscore],}"

button() {
  range="$1"
  bg="$2"
  label="$3"
  printf '#[range=user|%s]#[bg=%s,fg=%s]%s#[norange default]' "$range" "$bg" "$button_fg" "$label"
}

button_row() {
  index=0
  while [ "$#" -gt 0 ]; do
    range="$1"
    label="$2"
    if [ $((index % 2)) -eq 0 ]; then
      bg="$button_light"
    else
      bg="$button_dark"
    fi

    button "$range" "$bg" "$label"
    index=$((index + 1))
    shift 2
  done
}

click_only() {
  printf '#[underscore]%s#[nounderscore]' "$1"
}

menu_buttons="$(
  button_light='colour103'
  button_dark='colour67'
  button_fg='colour233'
  button_row \
    menu_k ' k ' \
    menu_c ' c ' \
    menu_j ' j ' \
    menu_a ' a ' \
    menu_t ' t ' \
    menu_v ' v ' \
    menu_C-o 'C-o' \
    menu_u ' u ' \
    menu_M-p 'M-p' \
    menu_f ' f ' \
    menu_H ' H '
)"
nq_ready="#[bg=colour28]#[fg=colour231]#[bold] ? #[nobold]"
nq_working="#[bg=colour136]#[fg=colour231] ? "
nq_button_label="#{?#{==:#{@ai_agent_running},0},#{?#{==:#{@tma_next_question_status},ready},${nq_ready},#{?#{==:#{@tma_next_question_status},working},${nq_working},$(click_only ' ? ')}},$(click_only ' ? ')}"
common_buttons=(
  sb_nq "$nq_button_label"
  sb_a "$(click_only ' a ')"
  sb_p30 "$(click_only '30m')"
  sb_back 'C-['
  sb_fwd 'C-]'
  sb_kc "$(click_only 'k-c')"
)
expanded_buttons="$(
  button_row "${common_buttons[@]}" \
    sb_g ' g ' \
    sb_ca ' A ' \
    sb_ma 'M-a' \
    sb_ls "$(click_only 'LS ')" \
    sb_cq 'C-q' \
    sb_l ' l ' \
    sb_s "$(click_only ' S ')" \
    sb_p70 "$(click_only '#{?#{==:#{@pane_focus_percent},80},80*,#{?#{||:#{==:#{@pane_focus_percent},70},#{==:#{@pane_focus_70},1}},70*,70%}}')" \
    sb_kp "$(click_only 'K-p')"
)"
# Start with the toggle and menus so they remain visible on narrow clients.
compact_row="$(button_row sb_more "$(click_only '>>>')")${menu_buttons}$(button_row "${common_buttons[@]}")"
expanded_row="$(button_row sb_less "$(click_only '<<<')")${menu_buttons}${expanded_buttons}"
tmux set-option -g @status-buttons-compact "$compact_row"
tmux set-option -g @status-buttons-full "$expanded_row"
expanded='#{==:#{@status-buttons-expanded},1}'
menu_row="#[align=left]#{?${expanded},#{E:@status-buttons-full},#{E:@status-buttons-compact}}"
# The next auto-switch target's name turns green, the same green as the ↻
# auto-switch mode symbol. Each occurrence is immediately followed by an explicit
# #[fg=...] before the window flags, so the green does not bleed past the name.
# @auto_switch_next_pane is kept current by refresh-next-pane.sh.
next_name="#{?#{&&:#{!=:#{@auto_switch_next_pane},},#{==:#{pane_id},#{@auto_switch_next_pane}}},#[fg=green],}#W"
window_format="#[list=on align=left]#{W:#[range=window|#{window_index}]#[bg=#{?#{==:#{e|m:#{window_index},2},0},${window_bg_even},${window_bg_odd}}]#[fg=#{?#{==:#{e|m:#{window_index},2},0},${window_fg_even},${window_fg_odd}}]#[bold]#I#[nobold]#[underscore]${next_name}${pending_badge}#[fg=#{?#{==:#{e|m:#{window_index},2},0},${window_fg_even},${window_fg_odd}}]#{window_flags}#[nounderscore]#[norange list=on default],#[range=window|#{window_index} list=focus]#[bg=${window_active_bg}]#[fg=${window_active_fg}]#[bold]#I#[nobold]#[underscore]${next_name}${pending_badge}#[fg=${window_active_fg}]#{window_flags}#[nounderscore]#[norange list=on default]}"
status_pane_id='#{?@status_anchor_pane,#{q:@status_anchor_pane},#{q:pane_id}}'
ai_summary="#(${HOME}/deploy/configs/tmux/script/print_ai_window_summary.sh #{client_width} ${status_pane_id})"
# While the job refreshes on resize, trim its cached output from the end too.
ai_summary="#{E;=/#{client_width};l:${ai_summary}}"

tmux set-option -g 'status-format[1]' "${window_format}#[nolist align=right]${ai_summary}"
tmux set-option -g 'status-format[2]' "$menu_row"
