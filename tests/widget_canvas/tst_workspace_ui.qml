import QtQuick
import QtTest
import "../../shell"

TestCase {
    id: test
    name: "WorkspaceUI"
    width: 800
    height: 400
    visible: true
    when: windowShown

    readonly property string filePrompt: "Open /tmp/Project Notes.md"
    readonly property var longChecklist: {
        const rows = [];
        for (let i = 1; i <= 20; i++)
            rows.push({type: "text", text: "Checklist item " + i});
        rows.push({type: "toggle", label: "Review last item", bind: "reviewed"});
        return {state: {reviewed: false}, layout: {type: "column", children: rows}};
    }

    Component {
        id: workspaceCards
        Item {
            property string label: "Project notes"
            property alias files: files
            property alias tasks: tasks
            WidgetCard {
                id: files
                width: 360
                height: 230
                widget: ({id: "project__files", section: "files", kind: "view", title: "Project",
                    data: {layout: {type: "entry", id: "notes", style: "files", number: 1,
                        label: parent.label, prompt: test.filePrompt}}})
            }
            WidgetCard {
                id: tasks
                x: 380
                width: 360
                height: 230
                widget: ({id: "project__tasks", section: "tasks", kind: "view", title: "Project",
                    data: test.longChecklist})
                onStateEdited: values => savedState = values
            }
        }
    }
    SignalSpy { id: submitted; signalName: "submitted" }

    function mountWorkspace() {
        const cards = createTemporaryObject(workspaceCards, test);
        verify(cards);
        verify(waitForPolish(cards.files));
        verify(waitForPolish(cards.tasks));
        return cards;
    }

    function test_file_entry_keyboard_submission() {
        const files = mountWorkspace().files;
        const entry = findChild(files, "control-notes");
        verify(entry);
        submitted.target = files;
        submitted.clear();
        entry.forceActiveFocus();
        verify(entry.activeFocus);
        keyClick(Qt.Key_Space);
        compare(submitted.count, 1);
        compare(submitted.signalArguments[0][0], filePrompt);
    }

    function test_checklist_and_scroll_survive_another_panel_update() {
        const cards = mountWorkspace();
        const last = findChild(cards.tasks, "control-reviewed");
        verify(last);
        let viewport = last.parent;
        while (viewport && !(viewport instanceof Flickable)) viewport = viewport.parent;
        verify(viewport);
        tryVerify(() => viewport.contentHeight > viewport.height);
        verify(last.mapToItem(viewport, 0, last.height).y > viewport.height);

        for (let i = 0; i < 12; i++)
            mouseWheel(viewport, 20, 60, 0, -720, Qt.NoButton, Qt.NoModifier, 30);
        tryCompare(viewport, "moving", false);
        verify(Math.round(last.mapToItem(viewport, 0, last.height).y) <= viewport.height);
        verify(last.mapToItem(viewport, 0, 0).y >= 0);
        mouseClick(last);
        verify(last.checked);
        const scrollY = viewport.contentY;

        cards.label = "Updated notes";
        verify(waitForPolish(cards.tasks));
        compare(findChild(cards.files, "control-notes").Accessible.name, "Updated notes");
        compare(cards.tasks.savedState.reviewed, true);
        compare(findChild(cards.tasks, "control-reviewed"), last);
        verify(last.checked);
        compare(viewport.contentY, scrollY);
    }
}
