#!/bin/sh
set -eu

# tmux runs both clipboard jobs with the target session's environment.
x11=
if [ -n "${DISPLAY:-}" ]; then
    if command -v xclip >/dev/null 2>&1; then
        x11=xclip
    elif command -v xsel >/dev/null 2>&1; then
        x11=xsel
    fi
fi

case "$1:$x11" in
    copy:xclip) exec xclip -selection clipboard -loops 0 -in ;;
    copy:xsel) exec xsel --clipboard --input ;;
    copy:)
        if command -v pbcopy >/dev/null 2>&1; then
            exec pbcopy
        fi
        exit 0
        ;;
    paste:xclip) set -- "$2" xclip -selection clipboard -o ;;
    paste:xsel) set -- "$2" xsel --clipboard --output ;;
    paste:)
        if ! command -v pbpaste >/dev/null 2>&1; then
            exec tmux paste-buffer -p -t "$2"
        fi
        set -- "$2" pbpaste
        ;;
esac

pane=$1
shift
clipboard_file=$(mktemp)
trap 'rm "$clipboard_file"' EXIT
"$@" > "$clipboard_file"

# Loading an empty clipboard creates no tmux buffer.
if [ -s "$clipboard_file" ]; then
    buffer=${clipboard_file##*/}
    tmux load-buffer -b "$buffer" "$clipboard_file" \; paste-buffer -p -d -b "$buffer" -t "$pane"
fi
