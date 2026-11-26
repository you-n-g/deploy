#!/usr/bin/env bash
set -euo pipefail

target="${1:?usage: tui-output.sh TARGET}"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
TRACK_SCRIPT="$SCRIPT_DIR/../script/track_ai_agent_state.sh"
source "$SCRIPT_DIR/../ai/lib.sh"

pane_id="$(tmux display-message -p -t "$target" '#{pane_id}')"
lock_dir="${TMUX_AI_STATE_TRACKER_LOCK_DIR:-/tmp}"
lock_file="$lock_dir/tmux-ai-state-tracker.${pane_id#%}.lock"
lock_path="$lock_file.d"
if command -v flock >/dev/null 2>&1; then
  exec 9>"$lock_file"
  if ! flock -n 9; then
    printf 'tui-output.sh: tracker already running for %s\n' "$pane_id" >&2
    exit 0
  fi
else
  if ! mkdir "$lock_path" 2>/dev/null; then
    lock_pid="$(cat "$lock_path/pid" 2>/dev/null || true)"
    if [[ -n "$lock_pid" ]] && kill -0 "$lock_pid" 2>/dev/null; then
      printf 'tui-output.sh: tracker already running for %s\n' "$pane_id" >&2
      exit 0
    fi
    rm -rf "$lock_path"
    mkdir "$lock_path"
  fi
  printf '%s\n' "$$" >"$lock_path/pid"
  trap 'rm -rf "$lock_path"' EXIT
fi

capture_recent_output() {
  local text

  text="$(tmux capture-pane -p -t "$pane_id" -S -80 | sed '/^[[:space:]]*$/d' | tail -n 20)"
  printf '%s\n' "$text"
}

# Track text changes in this pane. A split window's activity clock also
# advances when a sibling prints output.
# TODO NOTE (pane activity): use a native per-pane timestamp when available.
last_captured_text=""
pane_output_changed_at="$SECONDS"

# Choose a state change using the pane's current state and cached screen evidence.
#
# Inputs
# - Globals pane_id, activity, active_backend — the pane resolved from TARGET,
#   the window activity in Unix seconds from read_pane, and the detected backend.
# - Global running — the current foreground flag from read_pane.
# - Global CAPTURE_EVERY — periodic capture interval in seconds (default 30).
# - Environment TMUX_AI_STATE_TRACKER_RUNNING_IDLE_AFTER — minimum seconds
#   of unchanged pane text before checking for a missed end (default 10).
# - Bash SECONDS and EPOCHSECONDS — elapsed and Unix seconds. Older Bash uses
#   date +%s for the Unix timestamp.
# - Globals below — the capture and detection caches carried across ticks.
#
# Outputs
# - Globals captured_at, captured_activity — the capture completion time in Bash
#   SECONDS and the window activity it covers. An empty captured_activity
#   schedules a recapture on the next tick.
# - Globals last_captured_text, pane_output_changed_at — up to 20 nonblank lines
#   from the last capture and when they last changed, in Bash SECONDS.
# - Global detected_backend — the backend used to analyze last_captured_text.
# - Globals running_hint, foreground_marker — the backend's start hint (empty
#   or running with an optional tab-separated source) and the cached foreground
#   check (1 or 0, empty until checked). Changes in text or backend recompute
#   the hint and clear the check.
# - Global desired_state — empty to keep the current state, or running/idle
#   with a tab-separated source when available.
# - STDERR and exit 1 — the backend returned an unsupported state hint.
choose_desired_state() {
  local captured_text text_changed=0 idle_after

  desired_state=""
  # Window activity can come from a sibling pane. Also capture periodically.
  if [[ "$activity" != "$captured_activity" ]] || (( SECONDS - captured_at >= CAPTURE_EVERY )); then
    # Compare the clock before capturing. Say tmux reports activity in second
    # 05, we capture frame A at 05.200, then the pane repaints to B at 05.800.
    # tmux still reports 05. Marking 05 as covered would make the next tick
    # reuse A, potentially until the periodic capture. Leave captured_activity
    # empty in this case so the next tick captures again even if activity is 05.
    if (( ${EPOCHSECONDS:-$(date +%s)} > activity )); then
      captured_activity="$activity"
    else
      captured_activity=""
    fi
    captured_text="$(capture_recent_output)"
    if [[ "$captured_text" != "$last_captured_text" ]]; then
      last_captured_text="$captured_text"
      pane_output_changed_at="$SECONDS"
      text_changed=1
    fi
    captured_at=$SECONDS
  fi

  if (( text_changed )) || [[ "$active_backend" != "$detected_backend" ]]; then
    running_hint="$(tma_call "$active_backend" tui_state "$last_captured_text")"
    case "$running_hint" in
      ""|running|running$'\t'*) ;;
      *) printf 'Unsupported backend TUI state: %s\n' "$running_hint" >&2; exit 1 ;;
    esac
    detected_backend="$active_backend"
    foreground_marker=""
  fi

  # Recover a missed start when the pane is still marked non-running.
  if [[ "$running" != 1 ]]; then
    desired_state="$running_hint"
    return 0
  fi

  # Recover a missed end after the running pane has been quiet long enough.
  # TODO NOTE (turn termination): prefer native Interrupt/Stop/error events.
  # Observed ESC and API-error exits skipped Stop and left running set (2acdf66).
  # Codex 0.167.1 exposes Interrupt, but our hooks do not wire it yet. Verify its
  # cancellation coverage and a terminal event for API failures, then retire the
  # quiet-time + missing-footer heuristic for those paths.
  idle_after="${TMUX_AI_STATE_TRACKER_RUNNING_IDLE_AFTER:-10}"
  (( SECONDS - pane_output_changed_at >= idle_after )) || return 0

  # Silence alone is not evidence of an ended turn. During the model phase the
  # TUI only repaints when tokens arrive, so a stalled API stream freezes the
  # screen while the turn is very much alive -- measured here at 11s, 12s and
  # once 69s, all well past the timeout. The interrupt footer stays up through
  # all of it, so requiring its absence is what separates a stalled live turn
  # from a dead one.
  if [[ -z "$foreground_marker" ]]; then
    if tma_call "$active_backend" foreground_busy "$last_captured_text"; then
      foreground_marker=1
    else
      foreground_marker=0
    fi
  fi
  [[ "$foreground_marker" == "0" ]] || return 0

  # This covers Codex interrupt paths such as ESC, where the foreground turn is
  # cancelled in the TUI but the normal Stop hook does not fire.
  desired_state=$'idle\ttui-output:stale-running-idle'
}

# Report an observed transition to idle and remember the state for the next tick.
report_observed_idle_transition() {
  local current_state

  if [[ -n "$pending" ]]; then
    current_state=pending
  elif [[ "$running" == "1" || "$background" == "1" ]]; then
    current_state=busy
  else
    current_state=idle
  fi

  if [[ "$last_ai_state" == "busy" && "$current_state" == "idle" ]]; then
    # Notify the orchestrator through the shared state writer.
    AI_AGENT_STATE_SOURCE="tui-output:busy-to-idle" "$TRACK_SCRIPT" idle "$pane_id"
  fi
  last_ai_state="$current_state"
}

select_active_backend() {
  local found
  found="$(_find_ai_pid "$1")" || return 1
  _ai_pid_under_service "${found%% *}" "$1" && return 1
  active_backend="${found##* }"
  active_backend="${active_backend##*/}"
}

pane_has_ai_proc() {
  local root
  root="$(tmux display-message -p -t "$pane_id" '#{pane_pid}')" || return
  select_active_backend "$root"
}

wait_for_ai_proc() {
  local timeout="${TMUX_AI_STATE_TRACKER_STARTUP_WAIT:-10}"
  local deadline=$((SECONDS + timeout))

  while tmux display-message -p -t "$pane_id" '#{pane_id}' >/dev/null 2>&1; do
    if pane_has_ai_proc; then
      return 0
    fi
    if (( SECONDS >= deadline )); then
      return 1
    fi
    sleep 0.1
  done

  return 1
}

# One tmux round trip per loop for everything the loop needs: with a tracker
# per AI pane, several queries a second each kept the tmux server busy enough
# that status-line formats ran past tmux's 100 ms limit and flickered. Fails
# once the pane is gone.
read_pane() {
  local line
  # "|", not a tab: read collapses runs of whitespace separators, so empty
  # fields would shift. pending comes last and takes the rest of the line.
  line="$(tmux display-message -p -t "$pane_id" \
    '#{pane_pid}|#{window_activity}|#{@ai_agent_running}|#{@ai_agent_background}|#{@ai_agent_pending}' 2>/dev/null)" || return 1
  IFS='|' read -r pane_pid activity running background pending <<< "$line"
}

wait_for_ai_proc || exit 0
read_pane || exit 0
last_ai_state=""
report_observed_idle_transition
CAPTURE_EVERY="${TMUX_AI_STATE_TRACKER_CAPTURE_EVERY:-30}"
captured_activity=""
captured_at=0
detected_backend=""
running_hint=""
foreground_marker=""

while read_pane && select_active_backend "$pane_pid"; do
  report_observed_idle_transition
  choose_desired_state
  if [[ -n "$desired_state" ]]; then
    IFS=$'\t' read -r next_state state_source <<<"$desired_state"
    AI_AGENT_STATE_SOURCE="$state_source" "$TRACK_SCRIPT" "$next_state" "$pane_id"
  fi
  sleep "${TMUX_AI_STATE_TRACKER_INTERVAL:-1}"
done
