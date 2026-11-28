#!/usr/bin/env bash
# Open or reuse a lazygit window in SESSION at the git root of WORKDIR.
# prefix k L.
#
# Reuses a single lazygit window per session (found by @lazygit_window=1, or a
# pane already running lazygit in SESSION). If it is already showing the same
# git repo root, just switch to it; otherwise respawn that pane in the new repo
# root so the window is reused instead of spawning duplicates.
#
# usage: ensure_lazygit_window.sh SESSION [WORKDIR]
set -euo pipefail

WINDOW_NAME="lazygit"
PROCESS_NAME="${LAZYGIT_PROCESS_NAME:-lazygit}"
LAUNCH_CMD="${LAZYGIT_CMD:-zsh -ic 'exec lazygit'}"
SEP=$'\x1f'

SESSION="${1:?usage: ensure_lazygit_window.sh SESSION [WORKDIR]}"
WORKDIR="${2:-}"

if [[ -z "$WORKDIR" && -n "${TMUX_PANE:-}" ]]; then
  WORKDIR="$(tmux display-message -p -t "$TMUX_PANE" '#{pane_current_path}' 2>/dev/null || true)"
fi
WORKDIR="${WORKDIR:-$HOME}"

tmux has-session -t "=$SESSION" 2>/dev/null || {
  tmux display-message "lazygit: session 不存在: $SESSION"
  exit 1
}

if ! repo_root="$(git -C "$WORKDIR" rev-parse --show-toplevel 2>/dev/null)"; then
  tmux display-message "lazygit: 当前路径不是 git 仓库 ($WORKDIR)"
  exit 1
fi

ps_rows="$(ps -ax -o pid=,ppid=,comm= 2>/dev/null)"

pane_has_lazygit() {
  local target_pane_pid="$1"
  [[ "$target_pane_pid" =~ ^[0-9]+$ ]] || return 1

  awk -v root="$target_pane_pid" -v target_name="$PROCESS_NAME" '
    {
      line = $0
      sub(/^[[:space:]]+/, "", line)
      split(line, proc, /[[:space:]]+/)
      if (proc[1] !~ /^[0-9]+$/) next
      parent[proc[1]] = proc[2]
      name[proc[1]] = proc[3]
    }
    END {
      for (pid in name) {
        command = name[pid]
        sub(/^.*\//, "", command)
        if (command != target_name) continue

        current = pid
        while (current in parent) {
          if (current == root) exit 0
          if (current == parent[current]) break
          current = parent[current]
        }
      }
      exit 1
    }
  ' <(printf '%s\n' "$ps_rows")
}

find_tagged_window() {
  local win_id win_tag win_path
  while IFS="$SEP" read -r win_id win_tag win_path; do
    if [[ "$win_tag" == "1" ]]; then
      local p_id="" p_tag="" p_pid="" p_dead="" p_path=""
      local first_id="" first_pid="" first_dead="" first_path=""
      while IFS="$SEP" read -r p_id p_tag p_pid p_dead p_path; do
        if [[ -z "$first_id" ]]; then
          first_id="$p_id"
          first_pid="$p_pid"
          first_dead="$p_dead"
          first_path="$p_path"
        fi
        if [[ "$p_tag" == "1" ]]; then
          printf '%s%s%s%s%s%s%s%s%s%s%s\n' \
            "$win_id" "$SEP" "$p_id" "$SEP" "$win_path" "$SEP" "$p_pid" "$SEP" "$p_dead" "$SEP" "$p_path"
          return 0
        fi
      done < <(tmux list-panes -t "$win_id" -F "#{pane_id}${SEP}#{@lazygit_pane}${SEP}#{pane_pid}${SEP}#{pane_dead}${SEP}#{pane_current_path}")

      if [[ -n "$first_id" ]]; then
        printf '%s%s%s%s%s%s%s%s%s%s%s\n' \
          "$win_id" "$SEP" "$first_id" "$SEP" "$win_path" "$SEP" "$first_pid" "$SEP" "$first_dead" "$SEP" "$first_path"
        return 0
      fi
    fi
  done < <(tmux list-windows -t "=$SESSION" -F "#{window_id}${SEP}#{@lazygit_window}${SEP}#{@lazygit_path}")
  return 1
}

find_running_lazygit_pane() {
  local pane_rows
  pane_rows="$(tmux list-panes -s -t "=$SESSION" -F "#{window_id}${SEP}#{pane_id}${SEP}#{pane_pid}${SEP}#{pane_dead}${SEP}#{pane_current_path}")"

  awk -F "$SEP" -v sep="$SEP" -v target_name="$PROCESS_NAME" '
    FNR == NR {
      if ($3 ~ /^[0-9]+$/) {
        root_window[$3] = $1
        root_pane[$3] = $2
        root_dead[$3] = $4
        root_path[$3] = $5
        root_pid[$3] = 1
      }
      next
    }
    {
      line = $0
      sub(/^[[:space:]]+/, "", line)
      split(line, proc, /[[:space:]]+/)
      if (proc[1] !~ /^[0-9]+$/) next
      parent[proc[1]] = proc[2]
      name[proc[1]] = proc[3]
    }
    END {
      for (pid in name) {
        command = name[pid]
        sub(/^.*\//, "", command)
        if (command != target_name) continue

        current = pid
        while (current in parent) {
          if (current in root_pid) {
            candidate_window = root_window[current]
            candidate_pane = root_pane[current]
            candidate_window_number = substr(candidate_window, 2) + 0
            candidate_pane_number = substr(candidate_pane, 2) + 0
            if (best_window == "" || candidate_window_number < best_window_number ||
                (candidate_window_number == best_window_number && candidate_pane_number < best_pane_number)) {
              best_window = candidate_window
              best_pane = candidate_pane
              best_pid = current
              best_dead = root_dead[current]
              best_path = root_path[current]
              best_window_number = candidate_window_number
              best_pane_number = candidate_pane_number
            }
            break
          }
          if (current == parent[current]) break
          current = parent[current]
        }
      }
      if (best_window != "") {
        print best_window sep best_pane sep "" sep best_pid sep best_dead sep best_path
      }
    }
  ' <(printf '%s\n' "$pane_rows") <(printf '%s\n' "$ps_rows")
}

window_id=""
pane_id=""
current_repo=""
pane_pid=""
pane_dead=""
pane_path=""

if IFS="$SEP" read -r window_id pane_id current_repo pane_pid pane_dead pane_path < <(find_tagged_window); then
  :
elif IFS="$SEP" read -r window_id pane_id current_repo pane_pid pane_dead pane_path < <(find_running_lazygit_pane); then
  :
fi

if [[ -n "$window_id" ]]; then
  if [[ -z "$current_repo" && -n "$pane_path" ]]; then
    current_repo="$(git -C "$pane_path" rev-parse --show-toplevel 2>/dev/null || true)"
  fi

  if [[ "$current_repo" != "$repo_root" || "$pane_dead" == "1" ]] || ! pane_has_lazygit "$pane_pid"; then
    tmux respawn-pane -k -t "$pane_id" -c "$repo_root" "$LAUNCH_CMD"
  fi

  tmux set-window-option -t "$window_id" @lazygit_window 1
  tmux set-window-option -t "$window_id" @lazygit_path "$repo_root"
  tmux set-option -p -t "$pane_id" @lazygit_pane 1
else
  IFS="$SEP" read -r window_id pane_id < <(
    tmux new-window -d -P -F "#{window_id}${SEP}#{pane_id}" -t "=$SESSION:" -n "$WINDOW_NAME" -c "$repo_root" "$LAUNCH_CMD"
  )
  tmux set-window-option -t "$window_id" @lazygit_window 1
  tmux set-window-option -t "$window_id" @lazygit_path "$repo_root"
  tmux set-window-option -t "$window_id" automatic-rename off
  tmux set-option -p -t "$pane_id" @lazygit_pane 1
fi

if [[ -n "${TMUX:-}" ]]; then
  if [[ -n "$(tmux list-clients -F '#{client_name}' 2>/dev/null)" ]]; then
    tmux switch-client -t "=$SESSION"
  fi
  tmux select-window -t "$window_id"
  tmux select-pane -t "$pane_id"
else
  exec tmux attach-session -t "=$SESSION" \; select-window -t "$window_id" \; select-pane -t "$pane_id"
fi
