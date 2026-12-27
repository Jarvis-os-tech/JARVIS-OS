import QtTest
import "../../shell/Assistant.js" as Assistant

TestCase {
    name: "Assistant"

    function test_live_voice_status_expires_and_recovers() {
        const now = Date.parse("2026-11-03T00:00:00Z")
        const snapshot = {at: new Date(now).toISOString(), voice: "listening"}
        compare(Assistant.freshSnapshot(snapshot, now + 3999).voice, "listening")
        for (const time of [now - 1, now + 4000]) {
            const expired = Assistant.freshSnapshot(snapshot, time)
            compare(Assistant.suggest(expired, -1, -1, -1, 25, 8).key, "stale")
        }
        const updated = {at: new Date(now + 4000).toISOString(), voice: "mic muted"}
        const current = Assistant.freshSnapshot(updated, now + 4100)
        compare(Assistant.suggest(current, -1, -1, -1, 25, 8).action, "Audio")
    }

    function test_missing_readings_do_not_trigger_low_battery() {
        for (const value of [null, undefined, "0", -1, 101])
            compare(Assistant.percent(value), -1)
        compare(Assistant.percent(0), 0)
        compare(Assistant.reserveMinutes(-1, 3600, true), -1)
        compare(Assistant.reserveMinutes(15, 3600, false), -1)
        compare(Assistant.reserveMinutes(15, 3600, true), 0)
        compare(Assistant.reserveMinutes(30, 3600, true), 30)
    }

    function test_memory_forecast_ignores_brief_spikes() {
        const samples = Array.from({length: 10}, (_, i) => ({at: i * 5, used: 75 + i * 0.5}))
        compare(Assistant.minutesToPressure(samples), 2)
        compare(Assistant.minutesToPressure(samples.slice(1)), -1)
        samples[4].used = 95
        compare(Assistant.minutesToPressure(samples), -1)
    }

    function test_orb_docks_and_holds_a_free_corner() {
        const rightApp = {x: 600, y: 0, width: 600, height: 800};
        const leftCard = {x: 0, y: 0, width: 300, height: 240};
        const idle = Assistant.orbPlacement(1200, 800, [], "");
        compare(idle, {corner: "", size: 440, x: 380, y: 180});

        const active = Assistant.orbPlacement(1200, 800, [rightApp, leftCard], "");
        compare(active.corner, "bottom-left");
        verify(active.size < idle.size);
        verify(active.size > 0);
        compare(active.size, Assistant.orbCornerSize(1200, 800));

        const center = {x: 300, y: 200, width: 600, height: 400};
        compare(Assistant.orbPlacement(1200, 800, [center], active.corner), active);
        compare(Assistant.orbPlacement(1200, 800, [leftCard], active.corner), idle);

        const fullscreen = {x: 0, y: 0, width: 1200, height: 800};
        const fallback = Assistant.orbPlacement(1200, 800, [fullscreen], active.corner);
        compare(fallback.corner, "bottom-right");
        compare(fallback.size, active.size);
        compare(Assistant.orbPlacement(1200, 800, [], fallback.corner), idle);
    }
}
