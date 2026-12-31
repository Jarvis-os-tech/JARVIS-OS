import QtQuick
import QtTest
import "../../shell/island/views" as Views
import "../../shell/orbit" as Orbit
import "../../shell/StateColors.js" as StateColors

TestCase {
    name: "VoiceStateColors"
    when: windowShown
    width: 120; height: 120

    Orbit.AuraFieldOrbit { id: aura; width: 100; height: 100 }
    Views.Companion { id: companion }

    function test_each_state_has_one_colour_across_indicators() {
        const states = ["idle", "listening", "thinking", "speaking", "complete",
            "standby", "muted", "connecting", "error", "offline"];
        const seen = [];
        companion.reducedMotion = true; // skip ColorAnimation so the target colour is immediate
        for (const state of states) {
            const expected = StateColors.color(state);
            verify(seen.indexOf(expected) === -1, "duplicate colour for " + state);
            seen.push(expected);
            aura.orbitState = state;
            companion.voiceState = state;
            compare(aura.colorA, expected);
            compare(companion.primaryColor, expected);
        }
    }

    function test_aliases_share_canonical_colour() {
        compare(StateColors.color("processing"), StateColors.color("thinking"));
        compare(StateColors.color("disabled"), StateColors.color("muted"));
        compare(StateColors.color("alert"), StateColors.color("error"));
        compare(StateColors.color("ducked"), StateColors.color("listening"));
    }
}
