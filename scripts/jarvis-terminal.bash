# Source from an interactive Bash rc file after prompt setup.
[[ $- == *i* ]] || return 0
[[ -n ${BASH_VERSION:-} ]] || return 0
[[ ${_jarvis_terminal_installed:-} ]] && return 0
_jarvis_terminal_root=${JARVIS_TERMINAL_ROOT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)}
_jarvis_terminal_python=${JARVIS_TERMINAL_PYTHON:-$_jarvis_terminal_root/.venv/bin/python}
[[ -x $_jarvis_terminal_python ]] || _jarvis_terminal_python=${JARVIS_TERMINAL_PYTHON:-$_jarvis_terminal_root/venv/bin/python}
[[ -x $_jarvis_terminal_python ]] || _jarvis_terminal_python=$(command -v python3)
[[ -n $_jarvis_terminal_python ]] || { printf '%s\n' 'JARVIS terminal hook unavailable: Python missing' >&2; return 0; }
if [[ -n $(trap -p WINCH) ]]; then
    printf '%s\n' 'JARVIS terminal hook unavailable: existing SIGWINCH handler' >&2
    return 0
fi
_jarvis_terminal_python_run() {
    PYTHONPATH="$_jarvis_terminal_root${PYTHONPATH:+:$PYTHONPATH}" "$_jarvis_terminal_python" -P "$_jarvis_terminal_root/control/shell_terminal.py" "$@" >/dev/null 2>&1
}
_jarvis_terminal_disable() {
    if [[ $(trap -p WINCH) == "trap -- '_jarvis_terminal_serve' SIGWINCH" ]]; then
        trap - WINCH
        unset -f _jarvis_terminal_serve
    fi
    _jarvis_terminal_python_run disable || :
    unset -f _jarvis_terminal_disable _jarvis_terminal_python_run
    unset _jarvis_terminal_installed _jarvis_terminal_root _jarvis_terminal_python
}
_jarvis_terminal_serve() { _jarvis_terminal_python_run serve || :; }
trap '_jarvis_terminal_serve' WINCH
if ! _jarvis_terminal_python_run register; then
    trap - WINCH
    printf '%s\n' 'JARVIS terminal hook unavailable: shell registration failed' >&2
    return 0
fi
_jarvis_terminal_installed=1
