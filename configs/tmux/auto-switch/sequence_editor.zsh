#!/usr/bin/env -S zsh -f
# Fast entrypoint for the auto-switch sequence editor (`prefix + C-a`).
# Invoked via `zsh -f` so shell rc files are skipped; uses zsh's socket,
# mapfile and file builtins so opening and unchanged-exit spawn no helpers
# besides Vim itself.
emulate -L zsh
setopt errexit nounset pipefail

zmodload zsh/net/socket zsh/mapfile
zmodload -F zsh/files b:zf_mkdir b:zf_rm

script_dir="${0:A:h}"
vim_script="$script_dir/sequence_edit.vim"
sequence_edit_helper="$script_dir/sequence_edit.py"
worker_socket_dir="/tmp/tma-sequence-editor-$UID"
ranked_option="@auto_switch_ranked_panes"
focus_target="${1:-}"
scratch_dir=""

wait_after_error() {
  [[ -t 0 ]] || return 0
  printf '\nPress Enter to close...'
  read -r _ || true
}

cleanup() {
  local rc=$?
  if [[ -n "$scratch_dir" && -e "$scratch_dir" ]]; then
    zf_rm -rf -- "$scratch_dir" || true
  fi
  (( rc == 0 )) || wait_after_error
}
trap cleanup EXIT

run_sequence_edit_cli() {
  local -a py_argv
  if [[ -n "${SEQUENCE_EDIT_PYTHON:-}" ]]; then
    py_argv=("$SEQUENCE_EDIT_PYTHON")
  elif (( $+commands[uv] )); then
    py_argv=(uv run --no-config --no-project --python 3.11)
  else
    print -u2 "uv not found on PATH; sequence_edit.py needs it (module add uv-latest, then restart tmux)"
    return 1
  fi
  "${py_argv[@]}" "$sequence_edit_helper" "$@"
}

if [[ -n "${TMA_SEQUENCE_WORKER_SERVER:-}" && -t 1 ]]; then
  print -n 'Opening sequence editor...'
fi

scratch_dir="/tmp/auto-switch-sequence.$$.$RANDOM"
while ! zf_mkdir -m 700 "$scratch_dir" 2>/dev/null; do
  scratch_dir="/tmp/auto-switch-sequence.$$.$RANDOM"
done
tmp="$scratch_dir/sequence"
selected_file="$scratch_dir/selected"

ranked=""
focus_line="1"
focus_pane=""

if [[ -n "${TMA_SEQUENCE_WORKER_SERVER:-}" ]]; then
  worker_sock="$worker_socket_dir/$TMA_SEQUENCE_WORKER_SERVER.sock"
  if ! zsocket "$worker_sock" 2>/dev/null; then
    print -u2 "\nSequence editor worker unavailable. Reload the tmux configuration."
    exit 1
  fi
  fd=$REPLY
  printf 'prepare\n%s\n%s\n' "$tmp" "$focus_target" >&$fd
  if ! IFS= read -r -t 3 -u "$fd" result; then
    exec {fd}<&-
    print -u2 "\nSequence editor worker did not respond."
    exit 1
  fi
  if [[ "$result" != ok ]]; then
    exec {fd}<&-
    print -u2 "\nSequence editor worker: $result"
    exit 1
  fi
  if ! IFS= read -r -t 3 -u "$fd" ranked \
    || ! IFS= read -r -t 3 -u "$fd" focus_line \
    || ! IFS= read -r -t 3 -u "$fd" focus_pane; then
    exec {fd}<&-
    print -u2 "\nSequence editor worker returned an incomplete response."
    exit 1
  fi
  exec {fd}<&-
else
  prepared="$(run_sequence_edit_cli prepare "$tmp" "$focus_target")"
  {
    IFS= read -r ranked || true
    IFS= read -r focus_line || true
    IFS= read -r focus_pane || true
  } <<< "$prepared"
  focus_line="${focus_line:-1}"
fi

if [[ -n "${TMA_SEQUENCE_WORKER_SERVER:-}" && -t 1 ]]; then
  print -n '\r\e[2K'
fi

base_content="${mapfile[$tmp]}"

editor="${VISUAL:-${EDITOR:-vim}}"
editor_argv=(${=editor})
editor_cmd="${editor_argv[1]}"
editor_name="${editor_cmd:t}"
shift editor_argv
if [[ "$editor_name" == "vim" || "$editor_name" == "nvim" ]]; then
  editor_argv=("$editor_cmd" -u NONE -U NONE -N -i NONE "${editor_argv[@]}")
  if [[ -n "$focus_line" ]]; then
    editor_argv+=(-c "call cursor(${focus_line}, 1)")
  fi
  editor_argv+=(-c "execute 'source' fnameescape('${vim_script//\'/\'\'}')")
else
  editor_argv=("$editor_cmd" "${editor_argv[@]}")
fi

if ! TMA_SEQ_FOCUS_PANE="$focus_pane" TMA_SEQ_SELECTED_FILE="$selected_file" "${editor_argv[@]}" "$tmp"; then
  print -u2 "editor failed: $editor"
  exit 1
fi

after_content="${mapfile[$tmp]}"
if [[ "$after_content" != "$base_content" ]]; then
  base_file="$tmp.base"
  mapfile[$base_file]="$base_content"
  if [[ -n "${TMA_SEQUENCE_WORKER_SERVER:-}" ]]; then
    if ! zsocket "$worker_sock" 2>/dev/null; then
      print -u2 "Sequence editor worker unavailable. Reload the tmux configuration."
      exit 1
    fi
    fd=$REPLY
    printf 'apply\n%s\n%s\n' "$tmp" "$base_file" >&$fd
    if ! IFS= read -r -t 3 -u "$fd" result; then
      exec {fd}<&-
      print -u2 "Sequence editor worker did not respond."
      exit 1
    fi
    if [[ "$result" != ok ]]; then
      exec {fd}<&-
      print -u2 "Sequence editor worker: $result"
      exit 1
    fi
    if ! IFS= read -r -t 3 -u "$fd" ranked; then
      exec {fd}<&-
      print -u2 "Sequence editor worker returned an incomplete response."
      exit 1
    fi
    exec {fd}<&-
  else
    ranked="$(run_sequence_edit_cli apply "$tmp" --base "$base_file")"
    tmux set-option -gq "$ranked_option" "$ranked"
  fi
fi

if [[ -s "$selected_file" ]]; then
  selected_pane="${${mapfile[$selected_file]}%%$'\n'*}"
  if [[ -n "$selected_pane" ]]; then
    if ! pane_info="$(tmux display-message -p -t "$selected_pane" $'#{pane_id}\t#{session_name}\t#{window_id}' 2>/dev/null)" \
      || [[ -z "$pane_info" ]]; then
      print -u2 "selected pane does not resolve: $selected_pane"
      exit 1
    fi
    IFS=$'\t' read -r resolved_selected_pane session window_id <<< "$pane_info"
    if [[ " $ranked " != *" $resolved_selected_pane "* ]]; then
      live_ranked="$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)"
      if [[ "$after_content" != "$base_content" || " $live_ranked " != *" $resolved_selected_pane "* ]]; then
        print -u2 "selected pane is not in edited sequence: $resolved_selected_pane"
        exit 1
      fi
    fi
    if [[ -n "${TMA_SEQUENCE_CLIENT:-}" ]]; then
      tmux switch-client -c "$TMA_SEQUENCE_CLIENT" -t "$resolved_selected_pane"
    else
      tmux switch-client -t "$resolved_selected_pane" 2>/dev/null \
        || tmux select-window -t "$window_id" \; select-pane -t "$resolved_selected_pane"
    fi
  fi
fi
