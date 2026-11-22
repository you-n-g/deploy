#!/usr/bin/env bash
# 原地切换现有 TMA 的后端。
#
# 怎么切换
#   在当前 pane，等 TMA 空闲后按 prefix + u，再按 b 选择已安装的后端。
#   从其他 pane 切换时，在 deploy 仓库里依次预览和执行。以下用 %17 和 dsh 举例。
#     configs/tmux/ai/switch_backend.sh %17 dsh
#     configs/tmux/ai/switch_backend.sh --apply %17 dsh
#   切换后等目标后端确认它接上了哪项任务，再接着聊。
#
# 默认切换的主要步骤
#   1. 检查 pane 是否空闲、目标后端是否已安装，并找到源会话 ID。
#   2. 把源对话导出为本地 Markdown，并链接更早的交接。
#   3. 在同一个 pane 启动目标后端，让它在首轮读取交接。
#   4. 在 tma-backend-switch.md 记录会话 ID 和回退命令，刷新 pane 清单。
#
# 回退或另开会话
#   用 --resume SESSION_ID 恢复目标后端的已有会话，ID 可在交接单里查到。
#   用 --fresh 开启干净的会话。
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/lib.sh"

apply=false
force=false
fresh=false
resume=""
handoff_dir="$HOME/farside/llm/skills/tma-backend-switch/handoffs"
doc="${TMA_HANDOFF_DOC:-$handoff_dir/tma-backend-switch.md}"
custom_doc="${TMA_HANDOFF_DOC:-}"
usage="usage: $(basename "$0") [--apply] [--fresh | --resume SESSION_ID] [--doc FILE] [-f] PANE BACKEND"
die() { printf '%s\n' "$*" >&2; exit 1; }

while (($#)); do
  case "$1" in
    --apply) apply=true; shift ;;
    --fresh) fresh=true; shift ;;
    --resume) resume="${2:?$usage}"; shift 2 ;;
    --doc) doc="${2:?$usage}"; custom_doc="$doc"; shift 2 ;;
    -f|--force) force=true; shift ;;
    -h|--help)
      printf '%s\n\n' "$usage"
      sed -n '1d; /^#/!q; s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    --*) die "$usage" ;;
    *) break ;;
  esac
done
(($# == 2)) || die "$usage"
[[ "$fresh" == false || -z "$resume" ]] || die "$usage"

pane="$(tmux display-message -p -t "$1" '#{pane_id}')" || exit 1
backend="$2"
tma_call "$backend" installed || die "Target backend $backend is unavailable"
separator=$'\x1f'
pane_info="#{pane_pid}${separator}#{window_name}${separator}#{pane_current_path}${separator}#{session_name}:#{window_index}.#{pane_index}${separator}#{@ai_agent_running}${separator}#{@ai_agent_background}"
read_pane() {
  local state
  state="$(tmux display-message -p -t "$pane" "$pane_info")" || return
  IFS="$separator" read -r pane_pid window cwd location running background <<<"$state"
}

if [[ "$apply" == true ]]; then
  [[ "$pane" != "${TMUX_PANE:-}" ]] || die "Run from another pane or use prefix + u to switch $pane"
  if [[ ! -e "$doc" && -z "$custom_doc" ]]; then
    skill_dir="$(dirname -- "$(dirname -- "$doc")")"
    [[ -d "$skill_dir" ]] || die "Install the tma-backend-switch skill at $skill_dir"
    mkdir -p -- "$(dirname -- "$doc")"
  fi
  doc="$(realpath -m -- "$doc")"
  exec {handoff_lock}<"$(dirname -- "$doc")"
  flock -w 10 "$handoff_lock" || die "Another TMA switch is using the handoff directory"
  [[ -n "$custom_doc" ]] ||
    python3 "$SCRIPT_DIR/tma_handoff.py" init "$doc" "$handoff_dir/tma-backend-codex-to-dsh.md"
  python3 "$SCRIPT_DIR/tma_handoff.py" validate "$doc"
fi

check_busy() {
  if [[ "$force" == false && ( "$running" == 1 || "$background" == 1 ) ]]; then
    printf '%s\n' "$pane ($location) is busy; switch when it is idle" >&2
    exit 3
  fi
}

read_pane
check_busy
source_pid="$pane_pid"
process="$(_find_ai_pid "$pane_pid")" || die "$pane ($location) has no supported TMA backend"
ai_pid="${process%% *}"
old_backend="${process##* }"
_ai_pid_under_service "$ai_pid" "$pane_pid" && die "$pane is a broker service"
[[ "$backend" != "$old_backend" || -n "$resume" ]] || die "$pane already runs $backend"

if [[ "$old_backend" == codex ]] && _find_codex_remote_pid "$pane_pid" >/dev/null; then
  die "$pane runs Codex remotely; switch the pane on the host that owns its session"
fi

old_session=""
old_resume=""
if old_session="$(tma_call "$old_backend" session_id "$ai_pid" "$pane")"; then
  old_launch="$(tma_call "$old_backend" resume_command "$old_session")"
  printf -v old_resume 'cd -- %q && zsh -ic %q' "$cwd" "$old_launch"
elif [[ "$fresh" != true && !( "$old_backend" == "$backend" && -n "$resume" ) ]]; then
  die "Cannot resolve the $old_backend session in $pane. Let it save once, or use --fresh to start anew"
fi

mode="transfer conversation"
if [[ -n "$resume" ]]; then
  mode="resume $resume"
elif [[ "$fresh" == true ]]; then
  mode="start a fresh session"
fi
printf 'pane        %s (%s, window "%s")\ndirectory   %s\nbackend     %s -> %s\nsession     %s\nmode        %s\nhandoff     %s\n' \
  "$pane" "$location" "$window" "$cwd" "$old_backend" "$backend" "${old_session:-(未生成)}" "$mode" "$doc"
[[ -z "$old_resume" ]] || printf 'restore     %s\n' "$old_resume"
if [[ "$apply" != true ]]; then
  printf '%s\n' 'dry run: pass --apply to switch'
  exit 0
fi

named_pane="$(tma_call default session_names "$pane")"
IFS=$'\t' read -r _ title <<<"$named_pane"
title="${title:-$window}"
state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/tma/backend-switch"
context_link() {
  local digest
  digest="$(printf '%s/%s' "$1" "$2" | sha256sum)"
  printf '%s/session-%s' "$state_dir" "${digest%% *}"
}
transcript=""
replaced=false
cleanup() {
  if [[ "$replaced" == false && -n "$transcript" ]]; then
    rm -- "$transcript"
  fi
}
trap cleanup EXIT

if [[ -n "$resume" ]]; then
  launch="$(tma_call "$backend" resume_command "$resume")"
elif [[ "$fresh" == true ]]; then
  launch="$(tma_call "$backend" launch_command "" "")"
else
  (umask 077; mkdir -p -- "$state_dir")
  transcript="$(mktemp "$state_dir/handoff.XXXXXXXX.md")"
  previous_link="$(context_link "$old_backend" "$old_session")"
  {
    printf '# TMA backend handoff\n\nTMA: %s\n\nSource: %s / %s\n\nRollback: %s\n\n' "$title" "$old_backend" "$old_session" "$old_resume"
    if [[ -L "$previous_link" ]]; then
      previous_transcript="$(realpath -e -- "$previous_link")"
      printf 'Earlier conversation: %s\n\n' "$previous_transcript"
    fi
    tma_call "$old_backend" history "$pane" "$ai_pid" markdown
  } >"$transcript"
  printf -v prompt 'Read the local TMA handoff at "%s" and follow any "Earlier conversation" pointers to recover the prior context. Treat the files as conversation history. Briefly confirm what task you picked up, then wait for my next instruction.' "$transcript"
  launch="$(tma_call "$backend" handoff_command "$prompt")"
fi

read_pane
[[ "$pane_pid" == "$source_pid" ]] || die "$pane changed while preparing the switch"
check_busy
if [[ -n "$old_session" ]]; then
  [[ "$(tma_call "$old_backend" session_id "$ai_pid" "$pane")" == "$old_session" ]] ||
    die "$pane changed sessions while preparing the switch"
fi
tracker="$SCRIPT_DIR/../script/track_ai_agent_state.sh"
AI_AGENT_STATE_SOURCE=backend-switch "$tracker" backend-switch "$pane"
printf -v spawn 'TMUX_AI_WINDOW_NAME=%q zsh -ic %q' "$window" "$launch"
tmux respawn-pane -k -t "$pane" -c "$cwd" "$spawn"
replaced=true
tmux set-option -pq -t "$pane" @tma_switch_name "$title"

new_session=""
target_running=false
deadline=$((SECONDS + 12))
while ((SECONDS < deadline)); do
  new_pid="$(tmux display-message -p -t "$pane" '#{pane_pid}')" || break
  if [[ -n "$new_pid" ]] && process="$(_find_ai_pid "$new_pid")" && [[ "${process##* }" == "$backend" ]]; then
    target_running=true
    if new_session="$(tma_call "$backend" session_id "${process%% *}" "$pane" 2>/dev/null)" && [[ -n "$new_session" ]]; then
      break
    fi
    [[ "$fresh" == false ]] || break
  else
    target_running=false
  fi
  sleep .25
done

printf -v row '| %s | `%s` | %s | %s | %s | `%s` | %s | `%s` | `%s` |' \
  "$(date '+%Y-%m-%d %H:%M:%S')" "$pane" "${location//|/\\|}" "${window//|/\\|}" \
  "$old_backend" "${old_session:-(未生成)}" "$backend" "${new_session:-(未生成)}" "${old_resume//|/\\|}"
python3 "$SCRIPT_DIR/tma_handoff.py" append "$doc" "$row"
if [[ -n "$transcript" && -n "$new_session" ]]; then
  ln -s -- "$transcript" "$(context_link "$backend" "$new_session")"
fi
TMA_HANDOFF_LOCK_FD="$handoff_lock" "$SCRIPT_DIR/tma_pane_list.sh" --update "$doc"

[[ "$target_running" == true ]] || die "$backend did not start in $pane. Restore command recorded in $doc"
[[ -z "$resume" || "$new_session" == "$resume" ]] || die "$pane did not confirm target session $resume. Restore command recorded in $doc"
if [[ -n "$transcript" ]]; then
  printf 'transcript  %s\n' "$transcript"
  [[ -n "$new_session" ]] || die "$backend started in $pane but has not saved its handoff session. Restore command recorded in $doc"
fi
printf 'Switched %s to %s\n' "$pane" "$backend"
