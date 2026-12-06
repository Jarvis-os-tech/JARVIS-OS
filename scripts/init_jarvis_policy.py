#!/usr/bin/env python3
"""Initialize JARVIS kernel policy table with admin action rules matching uapi/linux/jarvis.h."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kernel.jarvis_dev import (
    JARVIS_POLICY_DANGEROUS,
    JARVIS_POLICY_ELEVATED,
    JARVIS_POLICY_FORBIDDEN,
    JARVIS_POLICY_SAFE,
    policy_add,
    policy_list,
    policy_reset,
)

# Policy rules in first-match-wins order:
# 1. Critical path-prefix protections (empty path_prefix "" matches any path)
# 2. Specific Server:tool rules
# 3. Default catch-all "*:*" rule last
# Format: (pattern, tier, ratelimit_per_min, path_prefix)
ADMIN_POLICIES: list[tuple[str, int, int, str]] = [
    # FORBIDDEN / DANGEROUS path-prefix rules
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/etc"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/usr"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/boot"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/sys"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/proc"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/sbin"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/bin"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/lib"),
    ("*:*", JARVIS_POLICY_FORBIDDEN, 0, "/lib64"),
    ("*:*", JARVIS_POLICY_DANGEROUS, 0, "/root"),

    # System lifecycle
    ("SystemMCP:reboot", JARVIS_POLICY_DANGEROUS, 1, ""),
    ("SystemMCP:shutdown", JARVIS_POLICY_DANGEROUS, 1, ""),
    ("SystemMCP:suspend", JARVIS_POLICY_ELEVATED, 5, ""),
    ("SystemMCP:hibernate", JARVIS_POLICY_ELEVATED, 2, ""),
    ("SystemMCP:lock", JARVIS_POLICY_SAFE, 0, ""),

    # Package management
    ("PackageMCP:install", JARVIS_POLICY_ELEVATED, 30, ""),
    ("PackageMCP:install_aur", JARVIS_POLICY_ELEVATED, 10, ""),
    ("PackageMCP:remove", JARVIS_POLICY_DANGEROUS, 2, ""),
    ("PackageMCP:upgrade", JARVIS_POLICY_ELEVATED, 5, ""),
    ("PackageMCP:upgrade_aur", JARVIS_POLICY_DANGEROUS, 1, ""),
    ("PackageMCP:clean_cache", JARVIS_POLICY_ELEVATED, 5, ""),

    # Filesystem
    ("FileSystemMCP:read_file", JARVIS_POLICY_SAFE, 0, ""),
    ("FileSystemMCP:list_directory", JARVIS_POLICY_SAFE, 0, ""),
    ("FileSystemMCP:get_file_info", JARVIS_POLICY_SAFE, 0, ""),
    ("FileSystemMCP:write_file", JARVIS_POLICY_ELEVATED, 30, ""),
    ("FileSystemMCP:create_directory", JARVIS_POLICY_ELEVATED, 20, ""),
    ("FileSystemMCP:delete_file", JARVIS_POLICY_DANGEROUS, 5, ""),
    ("FileSystemMCP:delete_directory", JARVIS_POLICY_DANGEROUS, 2, ""),
    ("FileSystemMCP:mount", JARVIS_POLICY_DANGEROUS, 2, ""),
    ("FileSystemMCP:unmount", JARVIS_POLICY_DANGEROUS, 2, ""),
    ("FileSystemMCP:*", JARVIS_POLICY_ELEVATED, 20, ""),

    # Services
    ("ServiceMCP:start", JARVIS_POLICY_ELEVATED, 30, ""),
    ("ServiceMCP:stop", JARVIS_POLICY_DANGEROUS, 5, ""),
    ("ServiceMCP:restart", JARVIS_POLICY_ELEVATED, 10, ""),
    ("ServiceMCP:disable", JARVIS_POLICY_DANGEROUS, 2, ""),
    ("ServiceMCP:enable", JARVIS_POLICY_ELEVATED, 10, ""),

    # Network
    ("NetworkMCP:wifi_connect", JARVIS_POLICY_ELEVATED, 10, ""),
    ("NetworkMCP:wifi_disconnect", JARVIS_POLICY_SAFE, 0, ""),
    ("NetworkMCP:vpn_connect", JARVIS_POLICY_DANGEROUS, 5, ""),
    ("NetworkMCP:vpn_disconnect", JARVIS_POLICY_ELEVATED, 5, ""),
    ("NetworkMCP:networking_toggle", JARVIS_POLICY_ELEVATED, 5, ""),
    ("NetworkMCP:wifi_toggle", JARVIS_POLICY_ELEVATED, 5, ""),

    # Bluetooth
    ("BluetoothMCP:pair", JARVIS_POLICY_ELEVATED, 10, ""),
    ("BluetoothMCP:unpair", JARVIS_POLICY_ELEVATED, 10, ""),
    ("BluetoothMCP:connect", JARVIS_POLICY_ELEVATED, 20, ""),
    ("BluetoothMCP:disconnect", JARVIS_POLICY_SAFE, 0, ""),
    ("BluetoothMCP:trust", JARVIS_POLICY_ELEVATED, 10, ""),

    # Shell / Commands / Config
    ("ShellMCP:run_command", JARVIS_POLICY_DANGEROUS, 20, ""),
    ("ShellMCP:run_script", JARVIS_POLICY_DANGEROUS, 10, ""),
    ("ShellMCP:approve_command", JARVIS_POLICY_ELEVATED, 0, ""),
    ("ShellMCP:deny_command", JARVIS_POLICY_ELEVATED, 0, ""),
    ("ShellMCP:*", JARVIS_POLICY_DANGEROUS, 20, ""),
    ("ConfigMCP:modify", JARVIS_POLICY_DANGEROUS, 2, ""),

    # Catch-all default (must be last)
    ("*:*", JARVIS_POLICY_ELEVATED, 60, ""),
]

_TIER_NAMES = ("SAFE", "ELEVATED", "DANGEROUS", "FORBIDDEN")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Initialize JARVIS kernel policy table.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset kernel policy table before adding rules (preserves first-match-wins order).",
    )
    args = parser.parse_args(argv)

    print("Initializing JARVIS kernel policy table...")
    if args.reset:
        if not policy_reset():
            print("  ✗ policy_reset() failed")
            return 1
        print("  ✓ policy_reset() succeeded")
        existing_keys: set[tuple[str, str]] = set()
    else:
        current = policy_list() or []
        existing_keys = {(r["pattern"], r["path_prefix"]) for r in current}
        if ("*:*", "") in existing_keys:
            print("  ! Catch-all '*:*' already present; skipping new rules (pass --reset to rebuild table)")

    success_count = 0
    skipped_count = 0
    fail_count = 0

    for pattern, tier, ratelimit_per_min, path_prefix in ADMIN_POLICIES:
        if not args.reset and ((pattern, path_prefix) in existing_keys or ("*:*", "") in existing_keys):
            skipped_count += 1
            continue
        if policy_add(pattern, tier, ratelimit_per_min, path_prefix=path_prefix):
            tier_name = _TIER_NAMES[tier]
            shown_path = path_prefix or "*"
            print(f"  ✓ {pattern} ({shown_path}) -> {tier_name} ({ratelimit_per_min}/min)")
            success_count += 1
        else:
            print(f"  ✗ {pattern} ({path_prefix or '*'}) -> FAILED")
            fail_count += 1

    print(f"\nDone: {success_count} added, {skipped_count} skipped, {fail_count} failed")

    print("\nCurrent policy table:")
    rules = policy_list()
    if rules:
        for rule in rules:
            tier_name = _TIER_NAMES[rule["tier"]]
            print(
                f"  {rule['pattern']} ({rule['path_prefix'] or '*'}) -> "
                f"{tier_name} ({rule['ratelimit_per_min']}/min)"
            )
    else:
        print("  (empty or inaccessible)")

    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
