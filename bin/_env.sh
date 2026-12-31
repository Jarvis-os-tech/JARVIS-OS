#!/usr/bin/env bash
# Shared safe .env loader for JARVIS bin/* wrappers.
# Parses valid KEY=VALUE and `export KEY=VALUE` lines without executing shell
# code, failing on stray non-assignment lines, or mutating the .env file.

jarvis_load_env() {
    local env_file="${1:-}"
    if [[ ! -f "$env_file" || ! -r "$env_file" ]]; then
        return 0
    fi
    local file_uid file_mode
    if [[ -L "$env_file" ]]; then
        printf 'Ignoring symlinked JARVIS environment file: %s\n' "$env_file" >&2
        return 0
    fi
    file_uid="$(stat -c '%u' -- "$env_file" 2>/dev/null)" || return 0
    file_mode="$(stat -c '%a' -- "$env_file" 2>/dev/null)" || return 0
    if [[ "$file_uid" != "$EUID" || ! "$file_mode" =~ ^[0-7]{3,4}$ \
            || "${file_mode: -2:1}" != 0 || "${file_mode: -1}" != 0 ]]; then
        printf 'Ignoring non-private JARVIS environment file: %s\n' "$env_file" >&2
        return 0
    fi

    local line key val first last
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        line="${line#"${line%%[![:space:]]*}"}"
        if [[ -z "$line" || "$line" == \#* ]]; then
            continue
        fi
        if [[ "$line" == export[[:space:]]* ]]; then
            line="${line#export}"
            line="${line#"${line%%[![:space:]]*}"}"
        fi
        if [[ "$line" != *=* ]]; then
            continue
        fi

        key="${line%%=*}"
        val="${line#*=}"
        key="${key%"${key##*[![:space:]]}"}"
        val="${val#"${val%%[![:space:]]*}"}"
        val="${val%"${val##*[![:space:]]}"}"

        if [[ ! "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
            continue
        fi

        if (( ${#val} >= 2 )); then
            first="${val:0:1}"
            last="${val: -1}"
            if [[ ( "$first" == '"' && "$last" == '"' ) || ( "$first" == "'" && "$last" == "'" ) ]]; then
                val="${val:1:${#val}-2}"
            fi
        fi

        export "$key=$val"
    done < "$env_file"
    return 0

}
jarvis_load_project_env() {
    if [[ "${JARVIS_TESTING:-0}" == "1" ]]; then
        jarvis_load_env "${XDG_CONFIG_HOME:-$HOME/.config}/jarvis-voice/.env"
        return 0
    fi
    local project_env="${1:-}"
    if [[ -f "$project_env" && ! -L "$project_env" ]]; then
        jarvis_load_env "$project_env"
    else
        jarvis_load_env "${XDG_CONFIG_HOME:-$HOME/.config}/jarvis-voice/.env"
    fi
}

jarvis_select_runtime() {
    local launcher="${1:-}" invocation="${BASH_SOURCE[1]:-}" runtime_root current resolved
    if [[ -n "${JARVIS_INSTALL_HOME:-}" ]]; then
        runtime_root="${JARVIS_INSTALL_HOME%/}/.local/share/jarvis-runtime"
    elif [[ "$invocation" != "$HOME/.local/bin/"* ]]; then
        [[ "$invocation" != */* ]] || return 0
        invocation="$(command -v -- "$invocation" 2>/dev/null || true)"
        [[ "$invocation" == "$HOME/.local/bin/"* ]] || return 0
        runtime_root="${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime"
    else
        runtime_root="${XDG_DATA_HOME:-$HOME/.local/share}/jarvis-runtime"
    fi
    current="$runtime_root/current"
    [[ -d "$runtime_root" && ! -L "$runtime_root" && -O "$runtime_root" && -L "$current" ]] || return 0
    resolved="$(readlink -f -- "$current")" || return 0
    case "$resolved" in
        "$runtime_root"/releases/*) ;;
        *) return 0 ;;
    esac
    [[ -d "$resolved" && ! -L "$resolved" && -O "$resolved" ]] || return 0
    local release_mode
    release_mode="$(stat -c '%a' -- "$resolved" 2>/dev/null)" || return 0
    [[ "$release_mode" =~ ^[0-7]{3,4}$ && "${release_mode: -2:1}" != [2367] \
        && "${release_mode: -1}" != [2367] ]] || return 0
    SCRIPT_DIR="$resolved"
}
