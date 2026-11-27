#!/usr/bin/env bash
set -euo pipefail

if [[ -n "${TMUX_PANE:-}" && -t 0 && -t 1 ]]; then
  dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  export TMA_AGY_PID="$$"
  AI_AGENT_STATE_SOURCE=agy-launch "$dir/../../script/track_ai_agent_state.sh" init "$TMUX_PANE"
fi

exec agy "$@"
