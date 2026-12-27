#!/usr/bin/env bash
# Shared safe .env loader for JARVIS bin/* wrappers.
# Parses valid KEY=VALUE and `export KEY=VALUE` lines without executing shell
# code, failing on stray non-assignment lines, or mutating the .env file.

jarvis_load_env() {
    local env_file="${1:-}"
    if [[ ! -f "$env_file" || ! -r "$env_file" ]]; then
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
