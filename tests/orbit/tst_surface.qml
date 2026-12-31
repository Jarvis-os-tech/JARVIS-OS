import QtQuick
import QtTest
import "../../shell"
import "../../shell/StateColors.js" as StateColors
TestCase {
    name: "NativeWidgetSurface"
    when: windowShown
    width: 500; height: 400
    visible: true
    Resonator {
        id: reactor
        width: 100
        active: true
        muted: false
        highlighted: false
        accent: StateColors.color("complete")
    }
    function test_content_controls_and_reactions() {
        const mic = findChild(reactor, "microphone");
        verify(mic !== null);
        compare(mic.border.color, "#34d399");
        reactor.accent = StateColors.color("alert");
        compare(mic.border.color, "#ef4444");
        reactor.highlighted = true;
        compare(mic.color, "#ef4444");
        reactor.highlighted = false;
        verify(mic.color !== mic.border.color);
    }
}
