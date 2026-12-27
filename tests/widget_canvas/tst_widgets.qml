import QtQuick
import QtTest
import "../../shell"
import "../../widgets" as Widgets
import "../../shell/ViewSchema.js" as Schema
import "../../widgets/TaskEvents.js" as Tasks

TestCase {
    id: test
    name: "ExistingShellWidgets"
    width: 650; height: 520; visible: true
    when: windowShown

    Component { id: cardComponent; WidgetCard { width: 600; height: 450 } }
    Widgets.InputBar { id: input; width: 600; onEdited: value => draft = value }
    SignalSpy { id: inputSubmitted; target: input; signalName: "submitted" }
    Component { id: viewComponent; GeneratedView { width: 600 } }
    property var activeView: null
    SignalSpy { id: submitted; target: test.activeView; signalName: "submitted" }
    property var activeCard: null
    SignalSpy { id: cardSubmitted; target: test.activeCard; signalName: "submitted" }
    SignalSpy { id: cardDismissed; target: test.activeCard; signalName: "dismissRequested" }

    function test_form_edits_survive_recreation_and_refresh() {
        const state = {topic: "My research", count: 4, removed: "old"};
        const view = createTemporaryObject(viewComponent, test, {
            specification: {state: {topic: "", count: 2}, layout: {type: "input", bind: "topic", label: "Topic"}},
            savedState: state
        });
        verify(view);
        compare(view.formState, {topic: "My research", count: 4});
        view.specification = {state: {topic: "", count: "new"}, layout: view.specification.layout};
        compare(view.formState, {topic: "My research", count: "new"});
        compare(findChild(view, "control-topic").text, "My research");
    }

    function test_input_rejects_empty_and_busy_submissions_and_keeps_draft_on_escape() {
        const field = findChild(input, "requestInput");
        inputSubmitted.clear();
        input.takeFocus();
        keyClick(Qt.Key_Space);
        keyClick(Qt.Key_Return);
        compare(inputSubmitted.count, 0);
        keyClick(Qt.Key_A);
        keyClick(Qt.Key_Escape);
        compare(input.draft, " a");
        keyClick(Qt.Key_Return);
        compare(inputSubmitted.count, 1);
        compare(inputSubmitted.signalArguments[0][0], input.draft);
        input.busy = true;
        verify(!field.enabled);
        keyClick(Qt.Key_Return);
        compare(inputSubmitted.count, 1);
        input.busy = false;
    }
    function viewSpec() {
        return {state: {hours: 4, rate: 25}, computed: {cost: {op: "multiply", args: [{ref: "hours"}, {ref: "rate"}]}},
            layout: {type: "column", children: [
                {type: "slider", id: "hours", label: "Hours", bind: "hours", min: 1, max: 12},
                {type: "metric", label: "Cost", value: {ref: "cost"}},
                {type: "button", id: "apply", label: "Use estimate", prompt: "Use {{hours}} hours, total {{cost}}"}
            ]}};
    }
    function test_generated_controls_recalculate_and_submit_selected_values() {
        activeView = createTemporaryObject(viewComponent, test, {specification: Schema.validate(viewSpec())});
        verify(activeView);
        compare(activeView.value({ref: "cost"}), 100);
        const slider = findChild(activeView, "control-hours"); verify(slider);
        slider.forceActiveFocus(); keyClick(Qt.Key_Right);
        compare(activeView.formState.hours, 5);
        compare(activeView.value({ref: "cost"}), 125);
        const action = findChild(activeView, "control-apply"); verify(action);
        submitted.clear(); action.forceActiveFocus(); keyClick(Qt.Key_Space);
        compare(submitted.count, 1);
        compare(submitted.signalArguments[0][0], "Use 5 hours, total 125");
        compare(submitted.signalArguments[0][1].hours, 5);
        activeView = null;
    }
    function test_generated_layouts_reject_code_cycles_and_unknown_bindings() {
        let failures = 0;
        for (const spec of [
            {layout: {type: "html", code: "alert(1)"}},
            {computed: {a: {ref: "a"}}, layout: {type: "text", text: "A"}},
            {state: {}, layout: {type: "input", label: "Bad", bind: "unknown"}}
        ]) { try { Schema.validate(spec); } catch (error) { failures++; } }
        compare(failures, 3);
        compare(Schema.resolve({op: "divide", args: [1, 0]}, {}, {}), "Unavailable");
    }
    function test_generated_canvas_and_nested_layout_render() {
        const spec = {state: {x: 200}, layout: {type: "row", children: [
            {type: "canvas", height: 180, shapes: [{type: "circle", x: {ref: "x"}, y: 500, r: 50}]},
            {type: "column", children: [{type: "heading", text: "Diagram"}, {type: "text", text: "Position {{x}}"}]}
        ]}};
        const view = createTemporaryObject(viewComponent, test, {specification: Schema.validate(spec)});
        verify(view); tryVerify(() => view.implicitHeight >= 180);
    }

    function test_required_native_form_blocks_empty_submission() {
        const spec = {state: {topic: ""}, layout: {type: "column", children: [
            {type: "input", bind: "topic", label: "Topic", placeholder: "Research topic", required: true},
            {type: "button", id: "send", label: "Research", prompt: "Research topic"}
        ]}};
        activeView = createTemporaryObject(viewComponent, test, {specification: Schema.validate(spec)});
        verify(activeView);
        const button = findChild(activeView, "control-send");
        const field = findChild(activeView, "control-topic");
        verify(button); verify(field); verify(!button.enabled);
        compare(field.placeholderText, "Research topic");
        activeView.edit("topic", "  "); verify(!button.enabled);
        field.forceActiveFocus(); keyClick(Qt.Key_A);
        verify(button.enabled);
        submitted.clear(); button.forceActiveFocus(); keyClick(Qt.Key_Space);
        compare(submitted.count, 1);
        verify(submitted.signalArguments[0][1].topic.trim().length > 0);
        activeView = null;
    }

    function test_workspace_entry_blocks_repeat_submission_while_busy() {
        activeView = createTemporaryObject(viewComponent, test, {specification: Schema.validate({state: {}, layout: {
            type: "entry", id: "file", label: "Notes", detail: "Project notes", style: "files", number: 1, prompt: "Open project notes"
        }})});
        verify(activeView);
        const button = findChild(activeView, "control-file"); verify(button);
        submitted.clear(); button.forceActiveFocus(); keyClick(Qt.Key_Space);
        compare(submitted.count, 1); compare(submitted.signalArguments[0][0], "Open project notes");
        activeView.busy = true;
        verify(!button.enabled);
        keyClick(Qt.Key_Space);
        mouseClick(button);
        compare(submitted.count, 1);
        activeView.busy = false;
        button.forceActiveFocus(); keyClick(Qt.Key_Space);
        compare(submitted.count, 2);
        activeView = null;
    }
    function test_task_reconnect_preserves_dismissal() {
        const event = taskEvent("running", 1);
        const first = Tasks.apply([], Tasks.initial(), taskBatch(event), 0);
        const hidden = Tasks.hide(first.state, event.widget_id);
        const resumed = Object.assign({}, event, {stream_id: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"});
        const updated = Tasks.apply([], hidden, taskBatch(resumed), 0);
        compare(updated.items.length, 0); compare(updated.state.stream_id, resumed.stream_id);
    }
    function renderedText(item, text) {
        if (item instanceof Text && item.text === text && item.visible) return item;
        for (const child of item.children) {
            const match = renderedText(child, text);
            if (match) return match;
        }
        return null;
    }
    function taskEvent(state, revision) {
        return {schema_version: 1, stream_id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", sequence: revision,
            task_id: "file_task:example", widget_id: "jtask_aaaaaaaaaaaaaaaaaaaaaaaa", source: "file_task",
            revision: revision, generation: 1, state: state, terminal: state === "completed",
            title: "Save notes", message: "Observed task state", updated_at: "2026-11-03T00:00:00Z",
            evidence: {verified: state === "completed", scope: state === "completed" ? "file_step_checks" : "none"},
            progress: {completed: state === "completed" ? 3 : 1, total: 3}};
    }
    function taskBatch(event) { return {schema_version: 1, stream_id: event.stream_id, cursor: event.sequence, events: [event]}; }
    function test_task_panel_renders_verified_state_and_evidence() {
        const event = taskEvent("completed", 2);
        const result = Tasks.apply([], Tasks.initial(), taskBatch(event), 100);
        const card = createTemporaryObject(cardComponent, test, {widget: Tasks.panel(result.state)});
        verify(card);
        tryVerify(() => !!renderedText(card, "Completed: Save notes\nObserved task state\nFile-step checks passed."));
        compare(result.items[0].data.progress, {completed: 3, total: 3});
    }
    function test_task_replay_cannot_overwrite_or_resurrect_a_completed_card() {
        const first = taskEvent("running", 1), last = taskEvent("completed", 2);
        let result = Tasks.apply([], Tasks.initial(), taskBatch(first), 0);
        result = Tasks.apply(result.items, result.state, taskBatch(last), 10);
        result = Tasks.apply(result.items, result.state, taskBatch(first), 20);
        compare(result.items.length, 1); compare(result.items[0].data.label, "Completed");
        const hidden = Tasks.hide(result.state, last.widget_id);
        compare(Tasks.apply([], hidden, taskBatch(last), 30).items.length, 0);
        const resumed = taskEvent("running", 3); resumed.generation = 2;
        compare(Tasks.apply([], hidden, taskBatch(resumed), 40).items.length, 1);
        let rejected = false;
        last.evidence.verified = false;
        try { Tasks.validate(last); } catch (error) { rejected = true; }
        verify(rejected);
    }
    function test_restored_task_cache_blocks_hidden_and_completed_replays() {
        const first = taskEvent("running", 1);
        const finished = Object.assign(taskEvent("completed", 2), {
            task_id: "file_task:other", widget_id: "jtask_" + "b".repeat(24)
        });
        const batch = taskBatch(finished);
        batch.events.unshift(first);
        const observed = Tasks.apply([], Tasks.initial(), batch, 0);
        const state = Tasks.hide(observed.state, first.widget_id);
        const restored = Tasks.restore(JSON.parse(JSON.stringify(state)), batch.events, state.panel_revision);
        batch.events = [Object.assign({}, first, {revision: 2, sequence: 3}),
                        Object.assign({}, finished, {revision: 3, sequence: 4})];
        batch.cursor = 4;
        const replay = Tasks.apply([], restored, batch, 120001);
        compare(replay.items.length, 0);
        compare(replay.state.latest[first.task_id].revision, 2);
        compare(replay.state.latest[finished.task_id].revision, 2);
    }
    function test_supported_card_renderers_data() {
        return [
            {tag: "text", value: {text: "<b>Plain text</b>"}, expected: "<b>Plain text</b>"},
            {tag: "table", value: {columns: ["Release", "Memory"], rows: [["A", "418 MiB"]]}, expected: "418 MiB"},
            {tag: "chart", value: {labels: ["A", "B"], values: [418, 462], unit: "MiB"}, expected: "A  ·  B MiB"},
            {tag: "progress", value: {text: "Reading sources", value: 1, maximum: 3}, expected: "Reading sources"},
            {tag: "view", value: viewSpec(), expected: "100"},
            {tag: "live", value: {meters: ["memory"]}, expected: "Unavailable"}
        ];
    }
    function test_supported_card_renderers(row) {
        const card = createTemporaryObject(cardComponent, test, {
            widget: {id: "example", kind: row.tag, title: "Example", data: row.value}
        });
        verify(card);
        tryVerify(() => !!renderedText(card, row.expected));
        compare(renderedText(card, row.expected).textFormat, Text.PlainText);
    }

    function choicesSpec() {
        return {
            state: {target_kind: "file", choice_count: 2, selected_index: 0, selected_id: "", selected_value: "", selected_label: ""},
            layout: {
                type: "column",
                children: [
                    {type: "text", text: "Multiple matches found", tone: "muted"},
                    {type: "choice", id: "opt_1", index: 1, label: "<b>notes-final.md</b>", detail: "~/Documents", value: "/home/user/Documents/notes-final.md", prompt: "Select choice 1: /home/user/Documents/notes-final.md"},
                    {type: "choice", id: "opt_2", index: 2, label: "notes-draft.md", detail: "~/Downloads", value: "/home/user/Downloads/notes-draft.md", prompt: "Select choice 2: /home/user/Downloads/notes-draft.md"}
                ]
            }
        };
    }

    function test_disambiguation_choices_support_click_digits_escape_and_plaintext() {
        const spec = Schema.validate(choicesSpec());
        const card = createTemporaryObject(cardComponent, test, {
            widget: {id: "pick", kind: "view", title: "Pick", data: spec}
        });
        verify(card); activeCard = card;
        const firstChoice = findChild(card, "control-opt_1");
        verify(firstChoice); verify(waitForRendering(firstChoice));
        compare(renderedText(firstChoice, "<b>notes-final.md</b>").textFormat, Text.PlainText);
        cardSubmitted.clear(); cardDismissed.clear();
        mouseClick(firstChoice);
        compare(cardSubmitted.count, 1);
        compare(cardSubmitted.signalArguments[0][0], "Select choice 1: /home/user/Documents/notes-final.md");
        compare(cardSubmitted.signalArguments[0][1].selected_index, 1);
        compare(cardSubmitted.signalArguments[0][1].selected_value, "/home/user/Documents/notes-final.md");

        firstChoice.forceActiveFocus();
        keyClick(Qt.Key_2);
        compare(cardSubmitted.count, 2);
        compare(cardSubmitted.signalArguments[1][0], "Select choice 2: /home/user/Downloads/notes-draft.md");
        compare(cardSubmitted.signalArguments[1][1].selected_index, 2);

        compare(cardSubmitted.signalArguments[1][1].selected_id, "opt_2");
        compare(cardSubmitted.signalArguments[1][1].selected_value, "/home/user/Downloads/notes-draft.md");
        verify(findChild(card, "control-opt_2").isSelected);

        keyClick(Qt.Key_Escape);
        compare(cardDismissed.count, 1);
        activeCard = null;
    }

    function test_digit_key_in_text_input_does_not_trigger_choice() {
        const spec = Schema.validate({
            state: {query: "", selected_index: 0, selected_id: "", selected_value: "", selected_label: ""},
            layout: {type: "column", children: [
                {type: "input", id: "q", label: "Filter", bind: "query"},
                {type: "choice", id: "c1", index: 1, label: "First", prompt: "Select choice 1: First"}
            ]}
        });
        activeView = createTemporaryObject(viewComponent, test, {specification: spec});
        verify(activeView);
        const field = findChild(activeView, "control-q"); verify(field);
        submitted.clear();
        field.forceActiveFocus(); keyClick(Qt.Key_1);
        compare(submitted.count, 0);
        compare(field.text, "1");
        activeView = null;
    }
}
