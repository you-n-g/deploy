tma_agy_command() { printf '%s\n' "$TMA_WRAPPER_ROOT/agy/launch.sh"; }

tma_agy_launch_command() {
  local model="$1" effort="$2" args=()
  shift 2
  [[ -z "$model" ]] || args+=(--model "$model")
  [[ -z "$effort" ]] || args+=(--effort "$effort")
  tma_quote_command "$(tma_agy_command)" "${args[@]}" "$@"
}

tma_agy_resume_command() { tma_agy_launch_command "" "" --conversation "$1"; }
tma_agy_handoff_command() { tma_agy_launch_command "" "" "--prompt-interactive=$1"; }

tma_agy_ready_for_input() {
  local screen
  screen="$(tmux capture-pane -p -t "$1")" || return
  # An empty prompt appears after agy finishes opening its terminal and workspace.
  grep -q '^>[[:blank:]]*$' <<< "$screen"
}

tma_agy_headless_command() {
  local work="$2" output="$3"
  shift 3
  printf 'cd -- %q && prompt="$(cat)" && ' "$work"
  tma_quote_command agy --output-format text "$@"
  printf -- '--print="$prompt" > %q' "$output"
}

tma_agy_next_question_command() {
  local agents="$2/.agents/agents"
  printf 'mkdir -p -- %q && cp -- %q %q && ' \
    "$agents" "$TMA_WRAPPER_ROOT/agy/next-question.md" "$agents/tma-next-question.md"
  tma_agy_headless_command "$1" "$2" "$3" --agent tma-next-question --effort low \
    --disable-slash-commands --settings '{"agentMode":"","toolPermission":"strict"}'
}

tma_agy_session_id() { python3 "$TMA_WRAPPER_ROOT/agy/session.py" id "$2" "$1"; }
tma_agy_history() { python3 "$TMA_WRAPPER_ROOT/agy/session.py" "${3:-markdown}" "$1" "$2"; }

tma_agy_skills_dir() { printf '%s\n' "$HOME/.gemini/antigravity-cli/skills"; }
tma_agy_install() { python3 "$TMA_WRAPPER_ROOT/agy/configure.py"; }
tma_agy_install_cli() (
  set -eo pipefail
  command -v agy >/dev/null || curl -fsSL https://antigravity.google/cli/install.sh | bash
)
