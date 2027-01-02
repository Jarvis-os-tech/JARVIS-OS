import QtQuick
import QtTest
import "../../shell/island/IslandModel.js" as Island

TestCase {
    name: "IslandModel"

    function test_safe_default_settings() {
        compare(Island.defaultSettings.style, "notch");
        compare(Island.defaultSettings.background, "black");
        compare(Island.defaultSettings.idleFace, "ticker");
        compare(Island.defaultSettings.keybind, "");
        compare(Island.defaultSettings.calendar, false);
        compare(Island.defaultSettings.notifications, false);
        compare(Island.defaultSettings.osd, false);
        compare(Island.defaultSettings.mic, false);
        compare(Island.defaultSettings.trackChange, false);
    }

}
