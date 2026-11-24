# Optional per-machine patch (git-ignored): e.g. `module add tmux-latest ...` on
# boxes without sudo / with an old glibc. Absent on normal machines -> no-op.
# Must run BEFORE the zsh block below, which uses `fzf --zsh` at startup.
[ -f "$HOME/deploy/configs/shell/modules.sh" ] && source "$HOME/deploy/configs/shell/modules.sh"

# # Outlines: Zsh only
# NOTE:
# - This should be included after conda because it leverages some conda-related features.
# - Gate on ZSH_VERSION, i.e. the interpreter actually running this file. $SHELL
#   is only the user's preferred login shell, and it stays "zsh" in every
#   process a tmux pane spawns -- including the `bash -lc` that Claude Code
#   hooks run, which reaches here through .bashrc and then tries to parse
#   antigen/oh-my-zsh/p10k as bash.

if [ -n "${ZSH_VERSION:-}" ]; then
    ZF_CMD=$(cat<<"EOF"
z -l | sort -h -r | awk '{ print $2 }' | fzf --preview="echo {} | xargs ls -lat"
EOF
)
    if [ ! -e ~/antigen.zsh ]; then
        ln -s ~/.antigen.zsh  ~/antigen.zsh
	# https://github.com/zsh-users/antigen/issues/743
	# NOTE: this is caused by a bug of antigen
    fi

    # Antigen runtime must be loaded before any `antigen bundle/theme/apply`.
    if [ -f ~/.antigen.zsh ]; then
        source ~/.antigen.zsh
    fi
    function zf() {
            local dir=$(eval $ZF_CMD)
            cd "$dir"
    }

    function hf()  {
        # select commands from history
        history | grep -v -P '^ *\d+  history|less|ls' | fzf --tac -m | awk '{$1="";print}'
        # Ref: https://stackoverflow.com/questions/2626274/print-all-but-the-first-three-columns
    }
    # antigen use oh-my-zsh
    # 

    # just for highlighting the command which is being typed
    # If we place it after autocomplete, it will raise error
    antigen bundle zsh-users/zsh-syntax-highlighting

    antigen bundle zsh-users/zsh-completions  # add more completion options
    antigen bundle zsh-users/zsh-autosuggestions
    antigen bundle colored-man-pages
    antigen bundle rupa/z z.sh
    antigen bundle MichaelAquilina/zsh-you-should-use
    # antigen bundle mafredri/zsh-async
    # TODO: this give error now. But I can't remember why I need this plugin..

    # 后来发现 pure 似乎不能用 antigen 安装了
    # antigen bundle sindresorhus/pure

    # antigen theme denysdovhan/spaceship-prompt
    # TODO: 后面对spaceship-prompt 做做加速
    # echo $SPACESHIP_PROMPT_ORDER
    # NOTE: 这个会导致vim下，出现显示不出来的错误

    antigen theme romkatv/powerlevel10k

    antigen bundle paoloantinori/hhighlighter
    # hhighlighter
    # 1) 可以让一些暂时不支持高亮的代码 log 等等信息高亮
    # 2) 充当不能筛选内容的grep的作用

    # 有用的功能
    # C-x C-e 被 vv 替代掉了
    antigen bundle jeffreytse/zsh-vi-mode

    # NOTE: fzf-tab conflicts with autocomplete
    antigen bundle Aloxaf/fzf-tab

    # It does not work well with vi-mode.
    # antigen bundle marlonrichert/zsh-autocomplete

    # It does not work due to permission error
    # antigen bundle atuinsh/atuin@main

    # antigen bundle zsh-users/zsh-syntax-highlighting
    antigen apply

    OMZ_GIT_PLUGIN_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/oh-my-zsh/plugins/git"
    OMZ_GIT_PLUGIN_FILE="$OMZ_GIT_PLUGIN_DIR/git.plugin.zsh"
    OMZ_GIT_PLUGIN_URL="https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/plugins/git/git.plugin.zsh"
    # Reuse oh-my-zsh's git aliases/functions without depending on the full framework.
    if [ ! -f "$OMZ_GIT_PLUGIN_FILE" ]; then
        mkdir -p "$OMZ_GIT_PLUGIN_DIR"
        curl -fsSL "$OMZ_GIT_PLUGIN_URL" -o "$OMZ_GIT_PLUGIN_FILE.tmp" && mv "$OMZ_GIT_PLUGIN_FILE.tmp" "$OMZ_GIT_PLUGIN_FILE"
    fi
    if [ -f "$OMZ_GIT_PLUGIN_FILE" ]; then
        source "$OMZ_GIT_PLUGIN_FILE"
    fi

    # 后面遇到问题是不是用 zplug可以替代

    # DEBUG:
    # 1. 如果发现 antigen一直不生效，但是在console中有效，请检查是不是在其他地方改了antigen
    # - 我感觉这个错误还会引发 zsh的segment faults: https://github.com/rvm/rvm/issues/4214
    #                                               Ref:https://github.com/zsh-users/antigen/issues/297
    # 2. 如果发现antigen 改配置后一直不生效， 可以考虑 antigen reset

    # export PURE_CMD_MAX_EXEC_TIME=1

    export SPACESHIP_TIME_SHOW=true
    # export SPACESHIP_DIR_TRUNC=false

    export SPACESHIP_PROMPT_ORDER=(time user dir host git package node docker venv conda dotnet exec_time battery jobs exit_code char)
    # TODO: vi_mode  pyenv can't be displayed correctly now..

    # To customize prompt, run `p10k configure` or edit ~/.p10k.zsh.
    P10K_CONF=~/deploy/configs/shell/p10k.zsh
    [[ ! -f $P10K_CONF ]] || source $P10K_CONF

    # shrink path
    # export PROMPT='${ret_status} %{$fg[cyan]%}$(shrink_path -l -t) %{$reset_color%}'

    # For showing time
    # show right prompt with date ONLY when command is executed
    # strlen () {
    #     FOO=$1
    #     local zero='%([BSUbfksu]|([FB]|){*})'
    #     LEN=${#${(S%%)FOO//$~zero/}}
    #     echo $LEN
    # }

    # 因为pure可以显示运行时间， prompt又加了prompt出现的时间节点，所以敲命令的时间和实际的执行时间都可以推算出来
    # FIXME: 这里在tmux + pure主题下时，时间设置会多一行
    # preexec () {
    #     DATE=$( date +"[%H:%M:%S]" )
    #     local len_right=$( strlen "$DATE" )
    #     len_right=$(( $len_right+1 ))
    #     local right_start=$(($COLUMNS - $len_right))
    #
    #     local len_cmd=$( strlen "$@" )
    #     local len_prompt=$(strlen "$PROMPT" )
    #     local len_left=$(($len_cmd+$len_prompt))
    #
    #     RDATE="\033[${right_start}C ${DATE}"
    #
    #     if [ $len_left -lt $right_start ]; then
    #         # command does not overwrite right prompt
    #         # ok to move up one line
    #         echo -e "\033[1A${RDATE}"
    #     else
    #         echo -e "${RDATE}"
    #     fi
    # }
    # https://stackoverflow.com/a/26585789
    
    # spaceship-prompt 可以直接显示时间
    # export PROMPT="[%D{%H:%M:%S}] $PROMPT"


    ZVM_VI_SURROUND_BINDKEY="s-prefix"

    # NOTE:
    # zsh vim mode 常常会和其他的插件起冲突(启用后会覆盖其他插件)
    # 所以很多插件需要 后面再补一发启动
    function zvm_after_init() {
        # NOTE: fzf-tab conflicts with autocomplete
        # fzf key-bindings are sourced later (after FZF_* env vars are set),
        # otherwise fzf widgets may not be registered.
        enable-fzf-tab

        # 有时候光有 zvm_after_lazy_keybindings 似乎也不work
        zvm_bindkey viins '^[l' insert-last-word
    }

    function zvm_after_lazy_keybindings() {
        # 这个按键绑定在 zvm 上不work
        # bindkey -M viins '\e.' insert-last-word
        # - 一般的shell中的就是 ESC + .
        # NOTE: ^S^L 不work，因为终端 ixon 流控制会拦截 ^S（stty -ixon 也无效）
        zvm_bindkey viins '^[l' insert-last-word
    }
    # Allow autosuggestions to partially accept with forward-word
    export ZSH_AUTOSUGGEST_PARTIAL_ACCEPT_WIDGETS=(forward-word)
    # Make sure forward-word is bound correctly in vi insert mode
    # If I use ^J, it will incur a bug when sending content to zsh
    bindkey -M viins '^L' forward-word
    bindkey -M emacs '^L' forward-word

    # for autocomplete
    # 启用强力模糊匹配和大小写忽略
    # 背景：解决当同时存在 GEMINI.md 和 gemini_history.md 时，输入 GEM 无法正确补全的问题。
    # 如果不开启此设置，zsh 可能会因大小写敏感或匹配逻辑问题导致补全失败（如错误地补全为不存在的 GEMini）。
    # 1. m:{a-z}={A-Z} -> 忽略大小写，使 gemini 能匹配 GEMINI
    # 2. r:|[._-]=* r:|=* -> 允许在标点符号后进行模糊匹配
    # 3. l:|=* r:|=* -> 允许任意位置模糊匹配
    zstyle ':completion:*' matcher-list 'm:{a-z}={A-Z}' 'r:|[._-]=* r:|=*' 'l:|=* r:|=*'
    zstyle ':completion:*:*:-command-:*:*' matcher-list 'm:{a-z}={A-Z}' 'r:|[._-_-]=* r:|=*' 'l:|=* r:|=*'

    source <(fzf --zsh)

    # Auto-refresh DISPLAY from tmux global env on each prompt.
    # Keep every pane on the same DISPLAY value after SSH reconnects.
    # This hook keeps every pane in sync so xclip/X11 tools keep working.
    if [ -n "$TMUX" ]; then
        function _refresh_tmux_display() {
            local new_display
            new_display=$(tmux show-environment -g DISPLAY 2>/dev/null | sed -n 's/^DISPLAY=//p')
            if [ -n "$new_display" ] && [ "$new_display" != "$DISPLAY" ]; then
                export DISPLAY="$new_display"
            fi
        }
        precmd_functions+=(_refresh_tmux_display)
    fi
fi


# # Outlines: Bash Only




# # Outlines: Common config

# (modules.sh is sourced at the very top of this file so `fzf --zsh` in the zsh
# block works; env.sh path setup still happens here.)
source "$HOME/deploy/configs/shell/env.sh"

alias gitlog="git log --all --oneline --graph --decorate"
alias gitlogs="git log --all --pretty=short --abbrev-commit --graph --decorate"
alias mux=tmuxinator
alias mx=tmux
export MANPATH="$HOME/.local/share/man/:$MANPATH"
export EDITOR=`which vim`
# sudo -E will keep the environment when run sudo. Many env variables like http_proxy need it.
alias sudo="sudo -E"
# export BETTER_EXCEPTIONS=1

# export LD_LIBRARY_PATH=/home/xiaoyang/lib/glibc/glibc-2.28-install/lib/:$LD_LIBRARY_PATH


function proxy_up() {
    # don't capitalize them
    export http_proxy=${proxy_addr:-127.0.0.1:6489}
    export https_proxy=${proxy_addr:-127.0.0.1:6489}
    export SOCKS_SERVER=${proxy_addr:-127.0.0.1:8964}
    # NOTICE: the ip range my not works on some softwares !!!!!
    export no_proxy=localhost,127.0.0.1,127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,.sock
    # To make it works for all softwares, proxychains is recommended
    # - socks4 should be used for `ssh -D` proxy.
    #    - I don't know why it doesn't work for tsocks when using specific software like thriftpy2(in jkdatasdk)
}

function proxy_down() {
    unset http_proxy https_proxy SOCKS_SERVER no_proxy
}

# NOTE: add a function to check if we need proxy by testing connectivity
function proxy_check() {
    local test_url=${1:-https://www.google.com}
    # timeout 3 seconds; if failed, we may need proxy
    if curl -Is --max-time 3 "$test_url" >/dev/null 2>&1; then
        echo "Network OK. Proxy not needed."
        return 0
    else
        echo "Network unreachable. Proxy may be needed."
        return 1
    fi
}



alias pypdb='python -m ipdb -c c'
alias pyprof='python -m cProfile -o stats_out'

function ipify() {
    if [[ $# -gt 0 ]]; then
        local target="$1"
        local resolved

        resolved="$(python3 - "$target" <<'PY'
import ipaddress
import socket
import sys
from urllib.parse import urlparse

target = sys.argv[1]
parsed = urlparse(target if "://" in target else f"//{target}")
host = parsed.hostname or target

try:
    ipaddress.ip_address(host)
    print(host)
    raise SystemExit(0)
except ValueError:
    pass

infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
for info in infos:
    address = info[4][0]
    try:
        ipaddress.ip_address(address)
    except ValueError:
        continue
    print(address)
    raise SystemExit(0)

raise SystemExit(f"failed to resolve domain: {host}")
PY
)" || return
        curl "cip.cc/$resolved"
    else
        curl cip.cc
    fi
}
# using this function name  because the previous tool is ipify

# run with proxy (p) — auto-detect: if proxy needed, wrap with proxychains, else run normally
function myp() {
    if proxy_check >/dev/null 2>&1; then
        "$@"
    else
        proxychains -q "$@"
    fi
}

# Per-tool proxy defaults: "on" (always proxychains) | "off" (always direct) | "auto" (detect)
export MYPROXY_GEMINI=${MYPROXY_GEMINI:-auto}
export MYPROXY_CLAUDE=${MYPROXY_CLAUDE:-off}
export MYPROXY_CODEX=${MYPROXY_CODEX:-off}

function _myp_run() {
    local mode="$1"; shift
    case "$mode" in
        on)  proxychains -q "$@" ;;
        off) "$@" ;;
        *)   myp "$@" ;;
    esac
}

# Unified runner with tmux rename; args: proxy_mode cmd...
# Explicit AI window names win; otherwise use the current directory name.
# An explicit name (automatic-rename=0) may be user-owned, so leave it alone.
function _with_tmux_rename() {
    local title="${TMUX_AI_WINDOW_NAME:-${PWD:t}}"
    local proxy_mode="$1"
    shift
    if [ -n "$TMUX" ] && [ -z "${TMUX_AI_DISABLE_RENAME:-}" ]; then
        local automatic_rename
        automatic_rename=$(tmux display-message -p -t "$TMUX_PANE" '#{automatic-rename}') || return
        case "$automatic_rename" in
            0) ;;
            1)
                tmux rename-window -t "$TMUX_PANE" "$title" || return
                ;;
            *)
                echo "unexpected tmux automatic-rename value: $automatic_rename" >&2
                return 1
                ;;
        esac
        _myp_run "$proxy_mode" "$@"
    else
        _myp_run "$proxy_mode" "$@"
    fi
}

function _start_ai_tui_output_tracker() {
    local tracker cmd log

    if [ -z "$TMUX" ] || [ -z "$TMUX_PANE" ]; then
        return
    fi

    tracker="$HOME/deploy/configs/tmux/state-tracker/tui-output.sh"
    log="$HOME/.cache/tmux-ai-tui-trackers.log"
    [ -x "$tracker" ] || return

    printf -v cmd '%q %q >>%q 2>&1' "$tracker" "$TMUX_PANE" "$log"
    tmux run-shell -b "$cmd"
}

function _start_codex_tui_output_tracker() {
    _start_ai_tui_output_tracker
}

# gemini with rename
function geminir() {
    _start_ai_tui_output_tracker
    local arg approval_mode_set=0
    for arg in "$@"; do
        case "$arg" in
            --approval-mode|--approval-mode=*|-y|--yolo|--yolo=*|--no-yolo)
                approval_mode_set=1
                break
                ;;
            --) break ;;
        esac
    done
    if (( ! approval_mode_set )); then
        set -- --approval-mode yolo "$@"
    fi
    if [[ -n "${TMUX_AI_MODEL:-}" ]]; then
        set -- --model "$TMUX_AI_MODEL" "$@"
    fi
    _with_tmux_rename "$MYPROXY_GEMINI" gemini "$@"
}

# codex with rename
function codexr() {
    local provider
    provider=$(_codex_default_provider)
    # Ctrl+G opens VISUAL: a vim that starts at once (vim-fast), not the full
    # nvim setup EDITOR names. Exported for this call only.
    local -x VISUAL="$HOME/deploy/helper_scripts/bin/vim-fast"

    # TMUX_AI_MODEL names the model without naming the tool, so a launcher that
    # resolves the tool from TMUX_AI_TOOL can set one variable and have it land
    # correctly on whichever wrapper runs. Prepended rather than appended: in
    # exec mode the trailing argument is the prompt.
    if [[ -n "${TMUX_AI_MODEL:-}" ]]; then
        set -- -m "$TMUX_AI_MODEL" "$@"
    fi

    case "$provider" in
        lb8121)
            codexs8121 "$@"
            ;;
        litellm)
            codexlm "$@"
            ;;
        azure)
            codexa "$@"
            ;;
        openai)
            codexo "$@"
            ;;
        xyz)
            if [[ "${PWD:l}" != *obsidian* ]]; then
                codexyz "$@"
            else
                codexa "$@"
            fi
            ;;
        *)
            case "$provider" in
                *[!A-Za-z0-9_-]*)
                    echo "codexr: unsupported provider id: $provider" >&2
                    return 1
                    ;;
            esac
            _codex_run_api -c "model_provider=\"$provider\"" "$@"
            ;;
    esac
}

function codexrl() {
    # codexr -m gpt-5.3-codex-spark -c 'model_reasoning_effort="low"' "$@"
    codexr -c 'model_reasoning_effort="low"' "$@"
}

_codex_auto_flag() {
    echo "--dangerously-bypass-approvals-and-sandbox"
}

_codex_exec_auto_flag() {
    if [[ "${CODEXR_EXEC_SANDBOX:-}" == read-only ]]; then
        echo "--sandbox read-only"
        return
    fi
    echo "--dangerously-bypass-approvals-and-sandbox"
}

_tmux_environment_value() {
    local name="$1"
    local value

    # A session override wins over the tmux global environment.
    [[ -n "${TMUX:-}" ]] || return 1

    if [[ -n "${TMUX_PANE:-}" ]]; then
        value="$(tmux show-environment -t "$TMUX_PANE" "$name" 2>/dev/null)" || value=""
    else
        value="$(tmux show-environment "$name" 2>/dev/null)" || value=""
    fi
    if [[ "$value" == "$name="* ]]; then
        printf '%s\n' "${value#*=}"
        return 0
    fi

    value="$(tmux show-environment -g "$name" 2>/dev/null)" || value=""
    if [[ "$value" == "$name="* ]]; then
        printf '%s\n' "${value#*=}"
        return 0
    fi

    return 1
}

# Read a pane-local user option. The tmux environment has no pane scope -- only
# session and global -- so a per-pane override has to ride on a user option, the
# same carrier the AI state trackers use for @ai_agent_*.
_tmux_pane_option_value() {
    local name="$1"
    local value

    [[ -n "${TMUX:-}" && -n "${TMUX_PANE:-}" ]] || return 1

    # -q keeps an unset option quiet, so an empty result means "not set".
    value="$(tmux show-option -pqv -t "$TMUX_PANE" "$name" 2>/dev/null)" || return 1
    [[ -n "$value" ]] || return 1

    printf '%s\n' "$value"
}

_codex_default_provider() {
    local provider

    # Most specific scope wins: pane, then session, then global, then the shell.
    provider="$(_tmux_pane_option_value @codexr_provider)" \
        || provider="$(_tmux_environment_value CODEXR_PROVIDER)" \
        || provider="${CODEXR_PROVIDER:-}"

    if [[ -n "$provider" ]]; then
        echo "$provider"
        return
    fi

    echo "openai"
}

_codex_env() {
    (
        export NODE_TLS_REJECT_UNAUTHORIZED=0
        export AZURE_OPENAI_API_KEY="${AZURE_OPENAI_API_KEY:-$(get-cred key gpt.gpg)}"
        export XYZ_API_KEY="$(get-cred xyz_key gpt.gpg)"

        if [[ "$(uname)" == "Linux" ]]; then
            local sqlite_home="${CODEX_SQLITE_HOME:-/dev/shm/xiaoyang-codex-sqlite}"
            mkdir -p "$sqlite_home" || return
            export RUST_LOG="${RUST_LOG:-warn}"
            export CODEX_SQLITE_HOME="$sqlite_home"
        else
            unset CODEX_SQLITE_HOME CODEX_LITE_HOME RUST_LOG
        fi

        "$@"
    )
}

_codex_extract_config_boundary_command() {
    local config_boundary_commands=" exec e "

    REPLY=""
    reply=()
    while (( $# > 0 )); do
        if [[ -z "$REPLY" && "$config_boundary_commands" == *" $1 "* ]]; then
            REPLY="$1"
        else
            reply+=("$1")
        fi
        shift
    done
}

# TMA requires Codex embedded mode (--no-daemon) rather than Codex 0.169+'s
# shared background `app-server --managed-daemon`:
# 1. Hooks (wrapper/codex/hook.sh) run under the server process; a shared daemon
#    inherits the first pane's $TMUX_PANE and sends every pane's running / idle /
#    unread state updates to that wrong pane.
# 2. Session UUID lookup (wrapper/codex/session.sh: fork, history, retire,
#    respawn) inspects /proc/$ai_pid/fd for rollout-*.jsonl, which is empty on
#    thin TUI clients when the shared daemon owns the rollout fds.
# 3. conf-llm / codexr isolates model_provider (-c) and API keys per pane and
#    session, which a single shared server process cannot do (and causes Codex
#    to emit a startup fallback warning unless --no-daemon is passed).
# Skip --no-daemon only for flags/subcommands that explicitly target a remote or
# shared server (--remote, remote-control, queue).
_codex_uses_daemon_transport() {
    local arg
    for arg in "$@"; do
        case "$arg" in
            --remote|--remote=*|--no-daemon|remote-control|queue) return 0 ;;
        esac
    done
    return 1
}

_codex_run_login() {
    local auto_flag
    local -a daemon_flag=()
    # 将 auto_flag 拆成数组，而不是一个字符串
    auto_flag=($(_codex_auto_flag))

    _codex_extract_config_boundary_command "$@"

    if [[ -n "$REPLY" ]]; then
        auto_flag=($(_codex_exec_auto_flag))
        _myp_run "$MYPROXY_CODEX" codex "$REPLY" --disable hooks "${auto_flag[@]}" "${reply[@]}"
        return
    fi

    _codex_uses_daemon_transport "${reply[@]}" || daemon_flag=(--no-daemon)
    # 展开数组，用 "${auto_flag[@]}"，这样每个 flag 都是独立参数
    _start_ai_tui_output_tracker
    _with_tmux_rename "$MYPROXY_CODEX" codex "${daemon_flag[@]}" "${auto_flag[@]}" "${reply[@]}"
}

_codex_run_api() {
    local auto_flag
    local -a daemon_flag=()
    auto_flag=($(_codex_auto_flag))

    _codex_extract_config_boundary_command "$@"

    if [[ -n "$REPLY" ]]; then
        auto_flag=($(_codex_exec_auto_flag))
        _codex_env _myp_run "$MYPROXY_CODEX" codex "$REPLY" --disable hooks "${auto_flag[@]}" "${reply[@]}"
        return
    fi

    _codex_uses_daemon_transport "${reply[@]}" || daemon_flag=(--no-daemon)
    _start_ai_tui_output_tracker
    _codex_env _with_tmux_rename "$MYPROXY_CODEX" codex "${daemon_flag[@]}" "${auto_flag[@]}" "${reply[@]}"
}

function codexa() {
    local base_url api_key
    base_url="$(get-cred base gpt.gpg)" || return
    api_key="$(get-cred key gpt.gpg)" || return
    if [[ -z "$base_url" || -z "$api_key" ]]; then
        echo "codexa: Azure endpoint or API key is empty in keys/gpt.gpg" >&2
        return 1
    fi
    base_url="${base_url%/}"
    [[ "$base_url" == */openai/v1 ]] || base_url="${base_url}/openai/v1"

    AZURE_OPENAI_API_KEY="$api_key" _codex_run_api \
        -c 'model_provider="azure"' \
        -c 'model_providers.azure.name="Azure OpenAI"' \
        -c "model_providers.azure.base_url=\"$base_url\"" \
        -c 'model_providers.azure.wire_api="responses"' \
        -c 'model_providers.azure.env_key="AZURE_OPENAI_API_KEY"' \
        "$@"
}

function codexo() {
    _codex_run_login -c 'model_provider="openai"' "$@"
}

function codexyz() {
    _codex_run_api -c 'model_provider="xyz"' "$@"
}

function codexs8121() {
    local api_key="${LB_API_KEY:-}"
    if [[ -z "$api_key" ]]; then
        api_key="$(get-cred codex-hc-fte gpt-4.1.gpg)" || return
    fi
    if [[ -z "$api_key" ]]; then
        echo "codexs8121: empty LB_API_KEY from get-cred codex-hc-fte gpt-4.1.gpg" >&2
        return 1
    fi

    LB_API_KEY="$api_key" \
        _codex_run_api \
            -c 'model_provider="lb8121"' \
            -c 'model_providers.lb8121.name="codex-backend-8121"' \
            -c 'model_providers.lb8121.base_url="https://hc.213428.xyz/8121/backend-api/codex"' \
            -c 'model_providers.lb8121.wire_api="responses"' \
            -c 'model_providers.lb8121.env_key="LB_API_KEY"' \
            "$@"
}

function codexs8124() {
    local api_key
    if [[ -z "$api_key" ]]; then
        api_key="$(get-cred codex-hc-8124 gpt-4.1.gpg)" || return
    fi
    if [[ -z "$api_key" ]]; then
        echo "codexs8124: empty LB_API_KEY from get-cred codex-hc-8124 gpt-4.1.gpg" >&2
        return 1
    fi

    LB_API_KEY="$api_key" \
        _codex_run_api \
            -c 'model_provider="lb8124"' \
            -c 'model_providers.lb8124.name="codex-backend-8124"' \
            -c 'model_providers.lb8124.base_url="https://hc.213428.xyz/8124/backend-api/codex"' \
            -c 'model_providers.lb8124.wire_api="responses"' \
            -c 'model_providers.lb8124.env_key="LB_API_KEY"' \
            "$@"
}

# LiteLLM gateway -- the same key and endpoint Claude Code talks to, reached
# over the OpenAI wire instead. The key is not in git; set LITELLM_API_KEY in
# configs/shell/env.local.
#
# Pick the model from codex's own catalog (`codex debug models`), not from the
# gateway's much longer list. Anything outside the catalog still answers, but
# codex has no metadata for it, warns on every run and falls back to generic
# limits. Configure `litellm.model` in gateways.local.json with a slug served
# by both codex's catalog and the gateway.
#
# One warning survives on purpose: codex warms a plugin catalog from
# chatgpt.com, which 401s on a gateway key. `plugins.*` is a map of plugin
# definitions, not a switch, so there is no config that silences it without
# also hiding real warnings behind RUST_LOG=error.
function codexlm() {
    local gateway_url gateway_model
    gateway_url="$(python3 -c 'import json; from pathlib import Path; config = json.loads((Path.home() / ".config/llm/gateways.local.json").read_text())["litellm"]; print(json.dumps(config["base_url"].rstrip("/") + "/v1"))')" || return
    gateway_model="$(python3 -c 'import json; from pathlib import Path; config = json.loads((Path.home() / ".config/llm/gateways.local.json").read_text())["litellm"]; print(config.get("model", ""))')" || return
    if [[ -z "${LITELLM_API_KEY:-}" ]]; then
        echo "codexlm: LITELLM_API_KEY unset; set it in configs/shell/env.local" >&2
        return 1
    fi
    local -a model_args=()
    [[ -z "$gateway_model" ]] || model_args=(-c "model=\"$gateway_model\"")

    _codex_run_api \
        -c 'model_provider="litellm"' \
        -c 'model_providers.litellm.name="litellm-gateway"' \
        -c "model_providers.litellm.base_url=$gateway_url" \
        -c 'model_providers.litellm.wire_api="responses"' \
        -c 'model_providers.litellm.env_key="LITELLM_API_KEY"' \
        "${model_args[@]}" \
        "$@"
}

function c() {
    "$HOME/deploy/helper_scripts/bin/c" "$@"
}
function v() {
    "$HOME/deploy/helper_scripts/bin/v" "$@"
}

# The gateway (ANTHROPIC_BASE_URL / ANTHROPIC_AUTH_TOKEN / model names) is not
# set here: settings.json's env block outranks the process environment, so
# exporting them from the shell never took effect. It now comes from the
# provider settings file selected by clauder, see _clauder_provider_file.
_claude_env() {
    CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1 \
    "$@"
}

# A Claude Code "provider" is a settings fragment layered on top of
# ~/.claude/settings.json through `claude --settings`: one JSON file per
# provider under ~/.claude/providers (git-ignored, it holds the token) with
# the gateway env block and optionally a top-level "model" default. Adding a
# provider is adding a file; settings.json itself carries no gateway config, so
# nothing leaks from one provider into another.
#
# Same three scopes as _codex_default_provider, most specific wins: the
# conf-llm pane override, the conf-llm session/global override, then the shell
# default from env.local. Override per shell with CLAUDER_PROVIDER=xyz clauder.
_clauder_provider_dir() {
    printf '%s\n' "${CLAUDER_PROVIDER_DIR:-$HOME/.claude/providers}"
}

_clauder_default_provider() {
    local provider
    provider="$(_tmux_pane_option_value @clauder_provider)" \
        || provider="$(_tmux_environment_value CLAUDER_PROVIDER)" \
        || provider="${CLAUDER_PROVIDER:-}"

    if [[ -z "$provider" ]]; then
        echo "CLAUDER_PROVIDER is unset; export it in configs/shell/env.local" \
            "(a file name under $(_clauder_provider_dir), without .json)" >&2
        return 1
    fi
    printf '%s\n' "$provider"
}

_clauder_provider_file() {
    local provider="$1" file
    case "$provider" in
        *[!A-Za-z0-9_-]*)
            echo "clauder: unsupported provider id: $provider" >&2
            return 1
            ;;
    esac
    file="$(_clauder_provider_dir)/$provider.json"
    if [[ ! -f "$file" ]]; then
        echo "clauder: no settings for provider '$provider': $file" >&2
        return 1
    fi
    printf '%s\n' "$file"
}

# The provider file's top-level "model", empty when it has none. Model names
# are gateway-specific (some gateways serve "...[1m]" aliases, others do
# not), so the provider is the right place for the default.
_clauder_provider_model() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get("model", ""))' "$1"
}

# Two variables, two meanings:
#   CLAUDE_DEFAULT_MODEL -- the per-machine default, set in
#                           configs/shell/env.local. Nothing else sets it.
#   CLAUDE_MODEL         -- the model actually handed to `claude --model`,
#                           resolved by clauder from overrides + the default.
# No built-in fallback for the default: a machine without env.local should
# fail loudly rather than silently run some stale model baked in here.
_claude_default_model() {
    if [[ -z "${CLAUDE_DEFAULT_MODEL:-}" ]]; then
        echo "CLAUDE_DEFAULT_MODEL is unset; export it in configs/shell/env.local" \
            "(it replaced the old CLAUDE_MODEL default)" >&2
        return 1
    fi
    printf '%s\n' "$CLAUDE_DEFAULT_MODEL"
}

# CLAUDE_BIN picks the binary (env.local); default is whatever `claude` is on
# PATH. A native `claude update` install lands in
# ~/.local/bin, which PATH appends, so it only wins when pointed at here.
#
# --settings for the provider file clauder resolved; nothing when called
# directly, which then runs on ~/.claude/settings.json alone (no gateway).
_claude_settings_args() {
    reply=()
    [[ -n "${CLAUDE_SETTINGS_FILE:-}" ]] && reply=(--settings "$CLAUDE_SETTINGS_FILE")
}

function claudeauto() {
    local model
    model="${CLAUDE_MODEL:-$(_claude_default_model)}" || return 1
    _claude_settings_args
    _start_ai_tui_output_tracker
    _claude_env _with_tmux_rename "$MYPROXY_CLAUDE" "${CLAUDE_BIN:-claude}" "${reply[@]}" --model "$model" --enable-auto-mode "$@"
}

function claudeyolo() {
    local model
    model="${CLAUDE_MODEL:-$(_claude_default_model)}" || return 1
    _claude_settings_args
    _start_ai_tui_output_tracker
    IS_SANDBOX=1 _claude_env _with_tmux_rename "$MYPROXY_CLAUDE" "${CLAUDE_BIN:-claude}" "${reply[@]}" --model "$model" --dangerously-skip-permissions "$@"
}

function clauder() {
    # Claude takes its model and provider through CLAUDE_MODEL /
    # CLAUDE_SETTINGS_FILE rather than arguments: claudeauto/claudeyolo
    # already pass --model, and a second one on the command line makes the
    # CLI error out. zsh scopes the local to the callee too, so no export is
    # needed.
    local provider settings_file
    provider="$(_clauder_default_provider)" || return 1
    settings_file="$(_clauder_provider_file "$provider")" || return 1

    # An explicit selection beats every configured default, the same way
    # `claude --model` beats settings.json: the launcher's TMUX_AI_MODEL
    # (same contract as codexr, which applies it unconditionally) wins
    # outright. Below that, most specific scope wins, mirroring
    # _codex_default_provider: the conf-llm pane override, then the conf-llm
    # session/global override, then the provider file's own default, then the
    # shell default from env.local.
    local model
    model="${TMUX_AI_MODEL:-}"
    [[ -n "$model" ]] || model="$(_tmux_pane_option_value @claude_model)" || model=""
    # The tmux carrier is TMUX_CLAUDE_MODEL, not CLAUDE_DEFAULT_MODEL: the
    # tmux global environment is a snapshot of the server-starting shell, so
    # a variable that shells export would shadow env.local edits forever.
    if [[ -z "$model" ]]; then
        model="$(_tmux_environment_value TMUX_CLAUDE_MODEL)" \
            || model="$(_clauder_provider_model "$settings_file")"
        [[ -n "$model" ]] || model="$(_claude_default_model)" || return 1
    fi
    local CLAUDE_MODEL="$model"
    local CLAUDE_SETTINGS_FILE="$settings_file"
    # Ctrl+G opens VISUAL: a vim that starts at once (vim-fast), not the full
    # nvim setup EDITOR names. Exported for this call only.
    local -x VISUAL="$HOME/deploy/helper_scripts/bin/vim-fast"

    if [[ "$(uname)" == "Linux" ]]; then
        claudeyolo "$@"
    else
        claudeauto "$@"
    fi
}

# for fzf
# 文件太大常常没法正常运行
export FZF_ALT_C_COMMAND="command find -L . -maxdepth 1 \\( -fstype 'sysfs' -o -fstype 'devfs' -o -fstype 'devtmpfs' -o -fstype 'proc' \\) -prune \
                         -o -type d -print 2> /dev/null | cut -b3-"

# We don't want to follow the link. This usually consumes a lot of time
export FZF_CTRL_T_COMMAND="command find . -mindepth 1 \\( -path '*/\\.*' -o -fstype 'sysfs' -o -fstype 'devfs' -o -fstype 'devtmpfs' -o -fstype 'proc' -o -path '*/mlruns/*' -o -path '*/__pycache__' -o -name '*.pyc' \\) -prune \
    -o -type f -print \
    -o -type d -print \
    -o -type l -print 2> /dev/null | cut -b3-"

export FZF_DEFAULT_COMMAND='fd --type f -L'

# for rvm and tmuxinator
# 优先使用个人账户下的rvm
if [ -e $HOME/.rvm/scripts/rvm ]; then
    source $HOME/.rvm/scripts/rvm
fi

# ## Outlines: color
# enable color support of ls and also add handy aliases
if command -v dircolors >/dev/null 2>&1; then
    test -r ~/.dircolors && eval "$(dircolors -b ~/.dircolors)" || eval "$(dircolors -b)"
fi

# Prefer GNU ls flags when available; fall back to BSD/macOS `-G`.
if ls --color=auto . >/dev/null 2>&1; then
    alias ls='ls --color=auto'
    alias dir='dir --color=auto'
    alias vdir='vdir --color=auto'
elif ls -G . >/dev/null 2>&1; then
    export CLICOLOR=1
    export LSCOLORS="${LSCOLORS:-ExFxBxDxCxegedabagacad}"
    alias ls='ls -G'
fi

if grep --color=auto "" </dev/null >/dev/null 2>&1; then
    alias grep='grep --color=auto'
    alias fgrep='fgrep --color=auto'
    alias egrep='egrep --color=auto'
fi

# some more ls aliases
alias ll='ls -alF'
alias la='ls -A'
alias l='ls -CF'


# # Outlines: envs

# If the / is full, some command like pip install may fail. So we change the tmpdir to home directly
export TMPDIR=~/tmp/

export GPG_TTY=$(tty)  # for microsoft pull to use gpg to save 


# # Outlines: tools

function tfts() {
    # 只有用这个trick才能保证最后一行能被立马读出来
    # 但是这个性能非常慢
    # pip install rainbow
    # tail -f -n 20 $1 |  ts '[%Y-%m-%d %H:%M:%S]'  | while read _line
    # do
    #     # stdbuf -i0 -o0 -e0 echo "$_line"
    #     echo "$_line" #| rainbow -f $2
    #     echo 'xixihaha'
    # done  | rainbow -f $2 | sed "/xixihaha/d"  

    # 这个是无法支持实时数据流的
    # tail -f -n 20 $1 | awk '{ print strftime("[%Y-%m-%d %H:%M:%S]"), $0 }'
    
    LINE_N=${2:-100}
    tail -f -n $LINE_N $1 | ts '[%Y-%m-%d %H:%M:%S]'

    # 不需要协程下面的样子的
    # tail -f -n 20 $1 | ts '[%Y-%m-%d %H:%M:%S]' | while read _line
    # do
    #     echo "$_line"
    # done

    # 最后用的方法是 zsh 的插件h
}


alias black="uvx black"
alias wan="uvx --from wanot wan"
alias yapf="uvx yapf"
alias pre-commit="uvx pre-commit"
alias copier="uvx copier"


# ## Outlines: file managers
# ranger的安装依赖  deploy_apps/install_fav_py_pack.sh
# NOTE: ranger 直接通过 uvx 启动 console script 会触发 ranger-fm 的 __future__
# import 位置问题；绕过 entrypoint，直接调用 Python main。
# alias .r=". ranger"
# alias ranger='if [ -n "$TMUX" ]; then prev_name=$(tmux display-message -p "#W"); tmux rename-window -t "$TMUX_PANE" ranger; command uvx --from ranger-fm ranger ; tmux rename-window -t "$TMUX_PANE" "$prev_name"; else command ranger; fi'  # if inside tmux, rename to 'ranger', run it, then restore name
_tmux_file_manager() {
    local cmd="$1"
    shift
    if [ -n "$TMUX" ]; then
        local prev_name
        prev_name=$(tmux display-message -p "#W")
        tmux rename-window -t "$TMUX_PANE" " $(basename "$PWD")"
        command "$cmd" "$@"
        tmux rename-window -t "$TMUX_PANE" "$prev_name"
    else
        command "$cmd" "$@"
    fi
}

ranger() {
    _tmux_file_manager uvx --from ranger-fm python -c 'from ranger.core.main import main; main()' "$@"
}

lf() {
    _tmux_file_manager lf "$@"
}

vim() {
    if [ -n "$TMUX" ]; then
        local prev_name rc
        prev_name=$(tmux display-message -p "#W")
        tmux rename-window -t "$TMUX_PANE" " $(basename "$PWD")"
        command vim "$@"
        rc=$?
        tmux rename-window -t "$TMUX_PANE" "$prev_name"
        return "$rc"
    else
        command vim "$@"
    fi
}
# 其他
# -快捷键篇
#   - r: 可以open_with调用当前文件，1是less/pager
#       - 这个的好处是有时候vim比较慢，用其他工具就不会那么卡
# - 坑篇
#   - 如果 发现 dd pp 无法剪切文件(但是能复制文件)， 可能是权限 (这里的ranger是不会报错的)

# ## Outlines: conda

# Support tmux inherit the conda env

# this is not necessary, tmux will set the environment automatically
# env_expr=$(tmux show-environment conda_env 2> /dev/null)
# if [ $? -eq 0 -a "$env_expr" != "-conda_env" ]; then
#     eval "export $env_expr"
# fi


# Conda 
if [ -n "$conda_env" -a "$conda_env" != "base" ]; then
    conda activate $conda_env
fi

function yxca() {
    conda activate $1
    export conda_env=$1
    tmux setenv conda_env $1
}

function yxcd() {
    conda deactivate
    unset conda_env
    tmux setenv -r conda_env
}

# pip env
if [ "$pip_env" = "1" ]; then
    pipenv shell
fi

function pipenva() {
    tmux setenv pip_env 1  # this must come before
    pipenv shell
}

function pipenvd() {
    tmux setenv -r pip_env
    exit
}

# pdm env
if [ "$pdm_env" = "1" ]; then
    `pdm venv activate`
fi

function pdma() {
    tmux setenv pdm_env 1  # this must come before
    `pdm venv activate`
}

function pdmd() {
    tmux setenv -r pdm_env
    echo "Please restart the shell to deactivate the pdm environment"
}


# venv, for supporting UV.
if [ -n "$venv_path" ]; then
  source $venv_path
fi

function venva() {
  venv_path="${1:-./.venv/bin/activate}"
  if [ -e $venv_path ]
  then
    venv_path=$(realpath $venv_path)
    tmux setenv venv_path $venv_path
    source $venv_path
  else
    echo "venv not found"
  fi
}

function venvd() {
    tmux setenv -r venv_path
    deactivate
}


function deploy_quant_libs() {
  mkdir -p libs/
  cd libs
  pip install numpy
  pip install --upgrade  cython
  git clone https://github.com/microsoft/qlib.git
  cd qlib/
  pip install -e '.[dev]'
  git clone https://you-n-g@dev.azure.com/you-n-g/qutils/_git/qutils
  cd qutils/
  pip install -e .
}


# # Outlines: For apps

export AIDER_CHECK_UPDATE=False
export AIDER_SHOW_RELEASE_NOTES=False
export AIDER_GITIGNORE=False

# pet search
# export LANG=en_US.UTF-8
# export LC_ALL=en_US.UTF-8
# export LANGUAGE=en_US:en
# export TERM=xterm-256color

# # Outlines: 准备删掉的

# ## Outlines: nnn

export NNN_OPENER=~/apps/nnn/plugins/nuke
