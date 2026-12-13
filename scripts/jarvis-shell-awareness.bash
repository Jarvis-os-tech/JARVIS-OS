# Source after prompt initialization in an interactive Bash shell.
[[ $- == *i* ]] || return 0
[[ ${_jarvis_awareness_installed:-} ]] && return 0
_jarvis_awareness_root=${JARVIS_AWARENESS_ROOT:-$HOME/.local/share/jarvis-runtime/current}
_jarvis_awareness_python=${JARVIS_AWARENESS_PYTHON:-${_jarvis_awareness_root%/*}/venv/bin/python}
[[ -x $_jarvis_awareness_python ]] || { printf '%s\n' 'JARVIS command hook unavailable: runtime missing' >&2; return 0; }
_jarvis_awareness_busy=0
_jarvis_awareness_ready=0
_jarvis_awareness_running=0
_jarvis_awareness_emit() {
    local dir=${XDG_RUNTIME_DIR:-/run/user/$UID}/jarvis/awareness
    [[ -S $dir/workspace.sock && ! -e $dir/paused ]] || return 0
    PYTHONPATH="$_jarvis_awareness_root" "$_jarvis_awareness_python" -P -S -m kernel.workspace_observer \
        event "$1" "$2" --shell-pid "$$" --pane-id "${TMUX_PANE:-}" >/dev/null 2>&1 || return 0
}
_jarvis_awareness_start() {
    [[ $_jarvis_awareness_busy == 0 && $_jarvis_awareness_running == 0 ]] || return 0
    _jarvis_awareness_busy=1
    local executable=${1%%[[:space:]]*}
    if [[ $executable =~ ^[a-zA-Z_][a-zA-Z0-9_]*(\[.*\])?\+?= ]]; then
        _jarvis_awareness_busy=0
        return 0
    fi
    executable=${executable##*/}
    if [[ $executable =~ ^[a-zA-Z0-9_.+-]{1,64}$ ]]; then
        _jarvis_awareness_emit start "$executable"
        _jarvis_awareness_running=1
    fi
    _jarvis_awareness_busy=0
}
_jarvis_awareness_debug() {
    [[ $_jarvis_awareness_ready == 1 && $BASH_COMMAND != _jarvis_awareness_* ]] || return 0
    _jarvis_awareness_ready=0
    _jarvis_awareness_start "$BASH_COMMAND"
}
_jarvis_awareness_prompt() {
    local status=$?
    _jarvis_awareness_ready=0
    _jarvis_awareness_busy=1
    if [[ $_jarvis_awareness_running == 1 ]]; then
        _jarvis_awareness_emit completed "$status"
    fi
    _jarvis_awareness_running=0
    _jarvis_awareness_busy=0
    return "$status"
}
_jarvis_awareness_arm() { _jarvis_awareness_ready=1; }
if declare -p preexec_functions precmd_functions &>/dev/null; then
    preexec_functions+=(_jarvis_awareness_start)
    precmd_functions=(_jarvis_awareness_prompt "${precmd_functions[@]}")
# Bash hides a caller's DEBUG trap inside sourced files; require its caller-side snapshot.
elif [[ $# -gt 0 && -z $1 && -z $(trap -p DEBUG) ]]; then
    if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == 'declare -a '* ]]; then
        PROMPT_COMMAND=(_jarvis_awareness_prompt "${PROMPT_COMMAND[@]}" _jarvis_awareness_arm)
    else
        PROMPT_COMMAND="_jarvis_awareness_prompt${PROMPT_COMMAND:+; $PROMPT_COMMAND}; _jarvis_awareness_arm"
    fi
    trap '_jarvis_awareness_debug' DEBUG
else
    printf '%s\n' 'JARVIS command hook unavailable: existing or unknown DEBUG trap' >&2
    return 0
fi
_jarvis_awareness_installed=1
_jarvis_awareness_emit ready ''
