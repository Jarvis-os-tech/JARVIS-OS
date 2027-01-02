import QtQuick
import QtTest
import "../../shell/orbit" as Orbit
import "../../shell/StateColors.js" as StateColors
import "../../shell/style" as Theme

TestCase {
    name: "VoiceStateColors"
    when: windowShown
    width: 120; height: 120

    Orbit.AuraFieldOrbit { id: aura; width: 100; height: 100 }

    function test_each_state_has_one_colour_in_orbit() {
        const states = ["idle", "listening", "thinking", "speaking", "complete",
            "standby", "muted", "connecting", "error", "offline"];
        const seen = [];
        for (const state of states) {
            const expected = StateColors.color(state, Theme.Style.voiceColors);
            verify(seen.indexOf(expected) === -1, "duplicate colour for " + state);
            seen.push(expected);
            aura.orbitState = state;
            compare(aura.colorA, expected);
        }
    }

    function test_aliases_share_canonical_colour() {
        compare(StateColors.color("processing"), StateColors.color("thinking"));
        compare(StateColors.color("disabled"), StateColors.color("muted"));
        compare(StateColors.color("alert"), StateColors.color("error"));
        compare(StateColors.color("ducked"), StateColors.color("listening"));
    }

    function test_theme_palette_changes_update_rendered_orbit_states() {
        const previous = Theme.Style.themeColors;
        Theme.Style.themeColors = {
            green: "#112233", accent: "#223344", yellow: "#334455",
            orange: "#445566", bright_green: "#556677", muted: "#667788",
            magenta: "#778899", blue: "#8899aa", red: "#99aabb",
            dark_foreground: "#667788"
        };
        try {
            const seen = [];
            for (const state of ["idle", "listening", "thinking", "speaking", "complete",
                "standby", "muted", "connecting", "error", "offline"]) {
                const expected = StateColors.color(state, Theme.Style.voiceColors);
                verify(seen.indexOf(expected) === -1, "duplicate themed colour for " + state);
                seen.push(expected);
                aura.orbitState = state;
                compare(aura.colorA, expected);
            }
        } finally {
            Theme.Style.themeColors = previous;
        }
    }
}
