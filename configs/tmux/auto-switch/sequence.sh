#!/usr/bin/env bash
set -euo pipefail

source "$HOME/deploy/configs/tmux/script/ai_label.sh"

script_dir="${BASH_SOURCE[0]%/*}"
if [[ "$script_dir" == "${BASH_SOURCE[0]}" ]]; then
  script_dir=.
fi
script_dir="${script_dir:-/}"
sequence_edit_helper="$script_dir/sequence_edit.py"
worker_socket_dir="/tmp/tma-sequence-editor-$UID"

# Keep editor/preview scratch files on local /tmp. TMPDIR may point into a
# shared home filesystem whose file-count quota can prevent the popup opening.

# sequence_edit.py uses typing syntax that needs Python >=3.9, but the host's
# system python3 is 3.6. Run it via uv pinned to Python 3.11. uv comes from
# `module add uv-latest` (configs/shell/modules.sh) and its bin propagates into
# tmux popups through the PATH inherited at tmux-server start. Fail loudly if uv
# is missing rather than silently falling back to an incompatible python. uv may
# download Python 3.11 when it isn't installed yet.
#
# --no-config: uv walks parent dirs looking for uv.toml. Panes running under
# shared scratch (/px/...) sit below a uv.toml we have no read permission on,
# which makes uv abort before the helper ever starts. This script needs no uv
# config at all, so opt out of the search entirely.
#
# SEQUENCE_EDIT_PYTHON overrides all of that with a plain interpreter path, set
# per machine in configs/shell/env.local. On hosts where uv lives on a network filesystem (a
# 64MB binary behind a FUSE/GCS mount with an LRU cache), every eviction turns
# `prefix C-a` into a multi-second stall re-fetching it at ~5MB/s, while a local
# python3.11 starts in 10ms. The helper imports nothing outside the stdlib, so
# uv is only ever supplying an interpreter >=3.9 here.
sequence_python() {
  if [[ -n "${SEQUENCE_EDIT_PYTHON:-}" ]]; then
    sequence_python_argv=("$SEQUENCE_EDIT_PYTHON")
    return
  fi
  command -v uv >/dev/null 2>&1 || {
    echo "uv not found on PATH; sequence_edit.py needs it (module add uv-latest, then restart tmux)" >&2
    exit 1
  }
  sequence_python_argv=(uv run --no-config --no-project --python 3.11)
}

run_sequence_edit() {
  local -a sequence_python_argv
  sequence_python
  "${sequence_python_argv[@]}" "$sequence_edit_helper" "$@"
}

if [[ "${1:-}" == serve ]]; then
  [[ $# == 3 && "$3" =~ ^[0-9]+$ ]] || { echo "usage: sequence.sh serve TMUX_SOCKET SERVER_PID" >&2; exit 2; }
  sequence_python
  exec "${sequence_python_argv[@]}" "$script_dir/sequence_worker.py" "$2" "$worker_socket_dir/$3.sock"
fi

usage() {
  cat >&2 <<'USAGE'
Usage:
  sequence.sh reset-current <pane>
  sequence.sh append-current <pane>
  sequence.sh prepend-current <pane>
  sequence.sh remove-current <pane>
  sequence.sh demote-current <pane>   move it just below the next pane auto-switch would pick
  sequence.sh edit [focus-pane]
  sequence.sh new-ranked-panes
  sequence.sh select-saved
  sequence.sh delete-saved <index>
  sequence.sh list-picker-rows
  sequence.sh list-saved
  sequence.sh show
  sequence.sh note              print the active sequence's note
  sequence.sh set-note          replace it with stdin (project-mindmap global mode)

Manage the auto-switch pane sequence stored in @auto_switch_ranked_panes.
Both AI panes and ordinary panes (shell, SSH, editor, etc.) can be added.
Saved ranked pane sequences are stored as newline-separated snapshots in
@auto_switch_saved_ranked_panes.

The active sequence's free-form note lives in @auto_switch_ranked_panes_note
and is edited below the "---" line in `edit`. A saved snapshot carries its own
note in a trailing tab-separated "note=" field, so saving and loading move the
note with the sequence.
USAGE
}

command_name="${1:-}"
[[ -n "$command_name" ]] || { usage; exit 2; }
shift

ranked_option="@auto_switch_ranked_panes"
saved_option="@auto_switch_saved_ranked_panes"
target_pane=""
edit_focus_target=""
saved_index=""
message=""
selection_cancelled=0

case "$command_name" in
  reset-current|append-current|prepend-current|remove-current|demote-current)
    target_pane="${1:-}"
    [[ -n "$target_pane" ]] || { echo "$command_name requires a pane target" >&2; exit 2; }
    shift
    ;;
  edit)
    edit_focus_target="${1:-}"
    [[ -z "$edit_focus_target" ]] || shift
    ;;
  delete-saved|preview-saved)
    saved_index="${1:-}"
    [[ -n "$saved_index" ]] || { echo "$command_name requires an index" >&2; exit 2; }
    shift
    ;;
  new-ranked-panes|select-saved|list-picker-rows|list-saved|show|note|set-note)
    ;;
  -h|--help)
    usage
    exit 0
    ;;
  *)
    echo "Unknown command: $command_name" >&2
    usage
    exit 2
    ;;
esac

[[ $# -eq 0 ]] || { echo "Unknown argument: $1" >&2; usage; exit 2; }

resolve_pane() {
  local pane
  pane="$(tmux display-message -p -t "$1" '#{pane_id}' 2>/dev/null)" || return 1
  [[ -n "$pane" ]] || return 1
  printf '%s\n' "$pane"
}

normalize_existing_sequence() {
  run_sequence_edit normalize "$1"
}

saved_ranked_panes() {
  tmux show-option -gqv "$saved_option" 2>/dev/null || true
}

# The note that belongs to the active sequence. Multi-line, stored raw: unlike
# a saved row this option holds one value, so newlines need no escaping. Read
# through the helper, which falls back to the note's disk copy when the option
# is empty after a tmux crash.
current_note() {
  run_sequence_edit note
}

# Goes through the helper so the note's disk copy (what the editor falls back to
# after a tmux crash) changes with it.
set_current_note() {
  run_sequence_edit set-note "$1"
}

encode_note() {
  run_sequence_edit encode-note "$1"
}

decode_note() {
  run_sequence_edit decode-note "$1"
}

# A saved row is "panes" or "panes<TAB>note=<escaped>". The legacy three-field
# "id<TAB>name<TAB>panes" shape is still read: the note field is recognised by
# its "note=" prefix, so the two cannot be confused.
saved_row_has_note() {
  local row="$1"

  [[ "$row" == *$'\t'note=* ]] || return 1
  [[ "${row#*$'\t'}" == note=* ]]
}

saved_sequence_from_row() {
  local row="$1" id name panes

  if saved_row_has_note "$row"; then
    printf '%s\n' "${row%%$'\t'*}"
  elif [[ "$row" == *$'\t'* ]]; then
    IFS=$'\t' read -r id name panes <<< "$row"
    printf '%s\n' "$panes"
  else
    printf '%s\n' "$row"
  fi
}

saved_note_from_row() {
  local row="$1" encoded

  saved_row_has_note "$row" || return 0
  encoded="${row#*$'\t'note=}"
  [[ -n "$encoded" ]] || return 0
  decode_note "$encoded"
}

saved_row_build() {
  local panes="$1" note="$2"

  if [[ -n "$note" ]]; then
    printf '%s\t%s\n' "$panes" "note=$(encode_note "$note")"
  else
    printf '%s\n' "$panes"
  fi
}

# Raw rows, so callers that rebuild the option keep each row's note attached.
saved_rows() {
  local row

  while IFS= read -r row; do
    [[ -n "$row" ]] || continue
    printf '%s\n' "$row"
  done <<< "$(saved_ranked_panes)"
}

saved_sequences() {
  local row sequence

  while IFS= read -r row; do
    [[ -n "$row" ]] || continue
    sequence="$(saved_sequence_from_row "$row")"
    [[ -n "$sequence" ]] || continue
    printf '%s\n' "$sequence"
  done <<< "$(saved_ranked_panes)"
}

current_ranked_sequence() {
  local raw normalized

  raw="$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)"
  normalized="$(normalize_existing_sequence "$raw")"
  if [[ "$normalized" != "$raw" ]]; then
    tmux set-option -gq "$ranked_option" "$normalized"
  fi
  printf '%s\n' "$normalized"
}

set_saved_sequences() {
  local rows="$1"

  if [[ -n "$rows" ]]; then
    tmux set-option -gq "$saved_option" "$rows"
  else
    tmux set-option -guq "$saved_option" 2>/dev/null || true
  fi
}

append_saved_sequence() {
  local new_sequence="$1" note="${2-}" rows="" row

  [[ -n "$new_sequence" ]] || return 0
  while IFS= read -r row; do
    [[ "$(saved_sequence_from_row "$row")" == "$new_sequence" ]] && continue
    rows="${rows:+$rows$'\n'}$row"
  done <<< "$(saved_rows)"
  rows="${rows:+$rows$'\n'}$(saved_row_build "$new_sequence" "$note")"
  set_saved_sequences "$rows"
}

new_ranked_panes() {
  local ranked saved_text=""

  ranked="$(current_ranked_sequence)"
  if [[ -n "$ranked" ]]; then
    append_saved_sequence "$ranked" "$(current_note)"
    saved_text="; saved previous list"
  fi

  tmux set-option -gq "$ranked_option" ""
  set_current_note ""
  message="started new empty auto-switch ranked panes${saved_text}"
}

saved_note_by_index() {
  local wanted="$1" index=0 row

  case "$wanted" in
    ''|*[!0-9]*) return 1 ;;
  esac
  while IFS= read -r row; do
    index=$((index + 1))
    if [[ "$index" == "$wanted" ]]; then
      saved_note_from_row "$row"
      return 0
    fi
  done <<< "$(saved_rows)"
  return 1
}

saved_sequence_by_index() {
  local wanted="$1" index=0 sequence

  case "$wanted" in
    ''|*[!0-9]*) return 1 ;;
  esac
  while IFS= read -r sequence; do
    [[ -n "$sequence" ]] || continue
    index=$((index + 1))
    if [[ "$index" == "$wanted" ]]; then
      printf '%s\n' "$sequence"
      return 0
    fi
  done <<< "$(saved_sequences)"
  return 1
}

delete_saved_sequence() {
  local wanted="$1" index=0 row rows="" deleted=0

  [[ "$wanted" != "__new__" ]] || return 0
  case "$wanted" in
    ''|*[!0-9]*) echo "saved ranked panes does not exist: $wanted" >&2; exit 1 ;;
  esac

  while IFS= read -r row; do
    index=$((index + 1))
    if [[ "$index" == "$wanted" ]]; then
      deleted=1
      continue
    fi
    rows="${rows:+$rows$'\n'}$row"
  done <<< "$(saved_rows)"

  [[ "$deleted" == "1" ]] || { echo "saved ranked panes does not exist: $wanted" >&2; exit 1; }
  set_saved_sequences "$rows"
}

load_saved_sequence() {
  local wanted="$1" index=0 row sequence found=0 selected="" selected_note=""
  local selected_normalized current_normalized current_note_text rows=""

  case "$wanted" in
    ''|*[!0-9]*) echo "saved ranked panes does not exist: $wanted" >&2; exit 1 ;;
  esac

  current_normalized="$(current_ranked_sequence)"
  current_note_text="$(current_note)"
  while IFS= read -r row; do
    index=$((index + 1))
    sequence="$(saved_sequence_from_row "$row")"
    if [[ "$index" == "$wanted" ]]; then
      found=1
      selected="$sequence"
      selected_note="$(saved_note_from_row "$row")"
      continue
    fi
    [[ -n "$current_normalized" && "$(normalize_existing_sequence "$sequence")" == "$current_normalized" ]] && continue
    rows="${rows:+$rows$'\n'}$row"
  done <<< "$(saved_rows)"

  [[ "$found" == "1" ]] || { echo "saved ranked panes does not exist: $wanted" >&2; exit 1; }
  selected_normalized="$(normalize_existing_sequence "$selected")"
  # The sequence being replaced goes back to the saved list with its own note,
  # so loading is a swap rather than a way to lose what you were looking at.
  if [[ -n "$current_normalized" && "$current_normalized" != "$selected_normalized" ]]; then
    rows="${rows:+$rows$'\n'}$(saved_row_build "$current_normalized" "$current_note_text")"
  fi

  set_saved_sequences "$rows"
  tmux set-option -gq "$ranked_option" "$selected_normalized"
  set_current_note "$selected_note"
  message="loaded saved ranked panes #$wanted: $(format_sequence "$selected_normalized")"
}

# With a third argument the note is pinned to it; without one the helper reads
# the active sequence's note out of the option.
write_edit_file() {
  local file="$1" ranked="$2"

  if [[ $# -ge 3 ]]; then
    run_sequence_edit write "$ranked" "$file" --note "$3"
  else
    run_sequence_edit write "$ranked" "$file"
  fi
}

format_sequence() {
  # One tmux call and one python start for the whole sequence (format_sequence.py);
  # labelling pane by pane in bash cost ~11 processes each and made loading a long list slow.
  tmux list-panes -a -F '#{pane_id}	#{session_name}	#{window_name}	#{@ai_agent_unread}	#{@ai_agent_running}	#{@ai_agent_background}	#{@ai_agent_pending}	#{@ai_agent_done}	#{@ai_agent_woke}	#{@ai_agent_attribute}' |
    python3 "$script_dir/format_sequence.py" "$1"
}

sequence_count() {
  local ranked="$1" pane count=0
  for pane in $ranked; do
    count=$((count + 1))
  done
  printf '%s\n' "$count"
}

line_count_label() {
  local total="$1" live="$2" unit="lines"

  [[ "$total" == "1" ]] && unit="line"
  printf '%s %s (%s live)\n' "$total" "$unit" "$live"
}

saved_live_sequence() {
  local index="$1" ranked

  if [[ "$index" == "__new__" ]]; then
    current_ranked_sequence
    return 0
  fi

  ranked="$(saved_sequence_by_index "$index")" || return 1
  normalize_existing_sequence "$ranked"
}

saved_list_rows() {
  local index=0 ranked live total live_total summary

  while IFS= read -r ranked; do
    [[ -n "$ranked" ]] || continue
    index=$((index + 1))
    live="$(normalize_existing_sequence "$ranked")"
    total="$(sequence_count "$ranked")"
    live_total="$(sequence_count "$live")"
    summary="$(format_sequence "$live")"
    printf '%s\t%s\t%s/%s live\t%s\n' "$index" "saved ranked panes #$index" "$live_total" "$total" "$summary"
  done <<< "$(saved_sequences)"
}

saved_picker_rows() {
  local index=0 ranked live live_count total_count

  ranked="$(current_ranked_sequence)"
  live_count="$(sequence_count "$ranked")"
  total_count="$(sequence_count "$ranked")"
  printf '%s\t%s %s\t%s\n' "__new__" "new" "$(line_count_label "$total_count" "$live_count")" "+ new ranked panes"

  while IFS= read -r ranked; do
    [[ -n "$ranked" ]] || continue
    index=$((index + 1))
    live="$(normalize_existing_sequence "$ranked")"
    total_count="$(sequence_count "$ranked")"
    live_count="$(sequence_count "$live")"
    printf '%s\t#%s %s\t%s\n' "$index" "$index" "$(line_count_label "$total_count" "$live_count")" "saved ranked panes #$index"
  done <<< "$(saved_sequences)"
}

preview_saved() {
  local index="$1" live tmp

  if [[ "$index" == "__new__" ]]; then
    live="$(saved_live_sequence "$index")"
    printf 'saved sequence: new ranked panes\n'
    printf 'action: save current active list into @auto_switch_saved_ranked_panes, then clear @auto_switch_ranked_panes\n\n'
    if [[ -z "$live" ]]; then
      echo "current active list is already empty"
      return 0
    fi
    tmp="$(mktemp "/tmp/auto-switch-saved-preview.XXXXXX")"
    trap 'rm -f "$tmp"' RETURN
    write_edit_file "$tmp" "$live"
    cat "$tmp"
    return 0
  fi

  live="$(saved_live_sequence "$index" || true)"
  [[ -n "$live" ]] || { echo "saved ranked panes does not exist or has no live panes: $index"; return 0; }

  printf 'saved sequence: #%s\n\n' "$index"

  tmp="$(mktemp "/tmp/auto-switch-saved-preview.XXXXXX")"
  trap 'rm -f "$tmp"' RETURN
  write_edit_file "$tmp" "$live" "$(saved_note_by_index "$index" || true)"
  cat "$tmp"
}

select_saved() {
  local rows selected index preview_cmd reload_cmd delete_cmd fzf_status

  rows="$(saved_picker_rows)"

  printf -v preview_cmd '%q preview-saved {1}' "$script_dir/sequence.sh"
  printf -v reload_cmd '%q list-picker-rows' "$script_dir/sequence.sh"
  printf -v delete_cmd '%q delete-saved {1}' "$script_dir/sequence.sh"
  set +e
  selected="$(
    printf '%s\n' "$rows" |
      fzf --ansi --reverse \
        --delimiter=$'\t' \
        --with-nth='2..' \
        --header='Enter load saved ranked panes  |  Ctrl-D delete saved row  |  first row starts a new empty active list' \
        --bind "ctrl-d:execute-silent($delete_cmd)+reload($reload_cmd)+refresh-preview" \
        --preview "$preview_cmd" \
        --preview-window 'right:70%,wrap'
  )"
  fzf_status=$?
  set -e

  case "$fzf_status" in
    0) ;;
    1|130)
      selection_cancelled=1
      return 0
      ;;
    *) return "$fzf_status" ;;
  esac

  if [[ -z "$selected" ]]; then
    selection_cancelled=1
    return 0
  fi
  index="${selected%%$'\t'*}"
  if [[ "$index" == "__new__" ]]; then
    new_ranked_panes
    return 0
  fi
  load_saved_sequence "$index"
}

case "$command_name" in
  reset-current)
    pane="$(resolve_pane "$target_pane")" || { echo "pane does not resolve: $target_pane" >&2; exit 1; }
    target_pane="$pane"
    ranked="$target_pane"
    tmux set-option -gq "$ranked_option" "$ranked"
    ;;
  append-current)
    pane="$(resolve_pane "$target_pane")" || { echo "pane does not resolve: $target_pane" >&2; exit 1; }
    target_pane="$pane"
    ranked="$(normalize_existing_sequence "$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)")"
    case " $ranked " in
      *" $target_pane "*) ;;
      *) ranked="${ranked:+$ranked }$target_pane" ;;
    esac
    tmux set-option -gq "$ranked_option" "$ranked"
    ;;
  prepend-current)
    pane="$(resolve_pane "$target_pane")" || { echo "pane does not resolve: $target_pane" >&2; exit 1; }
    target_pane="$pane"
    ranked="$(normalize_existing_sequence "$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)")"
    reordered="$target_pane"
    for pane in $ranked; do
      [[ "$pane" == "$target_pane" ]] && continue
      reordered="${reordered:+$reordered }$pane"
    done
    tmux set-option -gq "$ranked_option" "$reordered"
    # Show it now rather than at the next status-interval tick: the window
    # list underlines sequence members and greens the next target.
    "$script_dir/refresh-next-pane.sh" 2>/dev/null || true
    tmux refresh-client -S 2>/dev/null || true
    ;;
  remove-current)
    pane="$(resolve_pane "$target_pane")" || { echo "pane does not resolve: $target_pane" >&2; exit 1; }
    target_pane="$pane"
    ranked="$(normalize_existing_sequence "$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)")"
    remaining=""
    for pane in $ranked; do
      [[ "$pane" == "$target_pane" ]] && continue
      remaining="${remaining:+$remaining }$pane"
    done
    tmux set-option -gq "$ranked_option" "$remaining"
    "$script_dir/refresh-next-pane.sh" 2>/dev/null || true
    tmux refresh-client -S 2>/dev/null || true
    ;;
  demote-current)
    pane="$(resolve_pane "$target_pane")" || { echo "pane does not resolve: $target_pane" >&2; exit 1; }
    target_pane="$pane"
    ranked="$(normalize_existing_sequence "$(tmux show-option -gqv "$ranked_option" 2>/dev/null || true)")"
    read -r -a panes <<< "$ranked"
    for i in "${!panes[@]}"; do
      [[ "${panes[$i]}" == "$target_pane" ]] && break
    done
    if [[ "${panes[$i]:-}" != "$target_pane" ]]; then
      tmux display-message "auto-switch: $target_pane is not in the sequence"
      exit 1
    fi
    # Panes auto-switch would skip (running, pending, done, background with
    # nothing unread -- the rule in switch-next.sh) are passed over: moving
    # below one of them would not change what comes next. Land just below the
    # next switchable pane, or at the end when there is none.
    reordered=()
    placed=0
    for (( k = 0; k < ${#panes[@]}; k++ )); do
      (( k == i )) && continue
      reordered+=("${panes[$k]}")
      if (( k > i && ! placed )); then
        IFS='|' read -r running background pending done unread < <(tmux display-message -p -t "${panes[$k]}" \
          '#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_pending}|#{@ai_agent_done}|#{@ai_agent_unread}')
        if [[ "$running" != "1" && ( "$background" != "1" || "$unread" == "1" ) && -z "$pending" && -z "$done" ]]; then
          reordered+=("$target_pane")
          placed=1
        fi
      fi
    done
    (( placed )) || reordered+=("$target_pane")
    tmux set-option -gq "$ranked_option" "${reordered[*]}"
    "$script_dir/refresh-next-pane.sh" 2>/dev/null || true
    tmux refresh-client -S 2>/dev/null || true
    ;;
  edit)
    exec zsh -f "$script_dir/sequence_editor.zsh" "$edit_focus_target"
    ;;
  note)
    current_note
    exit 0
    ;;
  set-note)
    set_current_note "$(cat)"
    exit 0
    ;;
  new-ranked-panes)
    new_ranked_panes
    ;;
  delete-saved)
    delete_saved_sequence "$saved_index"
    exit 0
    ;;
  select-saved)
    select_saved
    ;;
  list-picker-rows)
    saved_picker_rows
    exit 0
    ;;
  list-saved)
    saved_list_rows
    exit 0
    ;;
  preview-saved)
    preview_saved "$saved_index"
    exit 0
    ;;
  show)
    ranked="$(current_ranked_sequence)"
    ;;
esac

if [[ "$command_name" == "edit" ]]; then
  exit 0
fi

if [[ "$selection_cancelled" == "1" ]]; then
  exit 0
fi

if [[ "$command_name" == "append-current" || "$command_name" == "prepend-current" || "$command_name" == "remove-current" || "$command_name" == "demote-current" ]]; then
  exit 0
fi

if [[ -z "$message" ]]; then
  message="auto-switch sequence: $(format_sequence "$ranked")"
fi
tmux display-message "$message"
