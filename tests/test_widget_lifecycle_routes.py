import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is needed to exercise the QML JavaScript handlers")
def test_widget_routes_gate_startup_and_preserve_live_task_panel():
    result = subprocess.run(
        ["node", "-"],
        check=False,
        input=r'''
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
function loadModel(path, imports = {}) {
    const source = fs.readFileSync(path, "utf8").replace(/^\.(pragma|import).*$/gm, "");
    vm.runInNewContext(source, imports);
    return imports;
}
const Contract = loadModel("widgets/TaskEventContract.js");
const Tasks = loadModel("widgets/TaskEvents.js", {Contract});
const Views = loadModel("widgets/ViewSchema.js");
const Widgets = loadModel("widgets/WidgetModel.js", {Views});
const Workspaces = loadModel("widgets/WorkspaceModel.js", {Widgets});
const Hud = loadModel("shell/HudModel.js");
const source = fs.readFileSync("shell/HudPreview.qml", "utf8");
function method(name, indent) {
    const pad = " ".repeat(indent);
    const expression = new RegExp("^" + pad + "(function " + name +
        "\\([^\\n]*\\).*?\\n[\\s\\S]*?)\\n" + pad + "}", "m");
    const match = source.match(expression);
    assert.ok(match, "Missing QML handler " + name);
    return (match[1] + "\n}").replace(/: string(?=[,) {])/g, "");
}
const scope = vm.createContext({
    Widgets, Workspaces, Hud, Tasks,
    desktopVisible: true, standaloneMode: false, liveMode: true,
    widgetSessionAvailable: false, sessionError: "", taskState: Tasks.initial(),
    tasksWidgetId: "jarvis_tasks", canvasOpen: false, lastWidgetId: "",
    sourceWidgets: [], entries: [], drafts: {}, submissionFeedback: {}, submissionErrors: {},
    workspaceState: Workspaces.initial(),
    sessionSaveTimer: {restart() {}}, saveSession() {},
    systemWidgetId: "jarvis_system_telemetry", audioWidgetId: "jarvis_audio_controls",
    mediaWidgetId: "jarvis_media_controls", deviceWidgetId: "jarvis_device_controls",
});
scope.root = scope;
const handlers = ["sessionUnavailable", "commit", "checkData", "event", "setGeometry",
    "clearWidgets", "clearHud", "showNativeWidget", "taskPanelUpdate", "showTasks"].map(name => method(name, 4));
handlers.push(...["present", "manage", "taskEvents"].map(name => method(name, 8)));
vm.runInContext(handlers.join("\n"), scope);
const event = (action, payload) => scope.event(JSON.stringify({action, id: "project", payload}));
const snapshot = {id: "project", kind: "text", title: "Project", data: {text: "First"}, revision: 2};
for (const action of ["spawn_widget", "update_widget", "pin_widget", "dismiss_widget", "restore_widget"])
    assert.equal(event(action, snapshot).retryable, true, action);
for (const handler of ["present", "manage", "taskEvents"])
    assert.equal(JSON.parse(scope[handler]("{")).retryable, true, handler);
assert.equal(scope.clearHud().retryable, true);
assert.equal(scope.clearWidgets(false).retryable, true);
assert.equal(scope.setGeometry("project", {}).retryable, true);
assert.equal(scope.showNativeWidget(scope.systemWidgetId, "System", "system_telemetry").retryable, true);
assert.equal(scope.sourceWidgets.length, 0);
assert.equal(Object.keys(scope.workspaceState.dismissed).length, 0);
assert.equal(scope.event('{"action":"set_voice_state","payload":{"state":"listening"}}').ok, true);
assert.equal(scope.previewVoiceState, "listening");
scope.sessionError = "Cannot load saved widget state";
assert.equal(scope.clearHud().retryable, false);
assert.equal(scope.clearHud().error, scope.sessionError);
scope.widgetSessionAvailable = true;
scope.sessionError = "";
assert.equal(JSON.parse(scope.present(JSON.stringify(snapshot))).ok, true);
assert.equal(event("update_widget", {data: {text: "Unversioned"}}).stale, true);
assert.equal(event("update_widget", {revision: 1, data: {text: "Older"}}).stale, true);
assert.equal(event("update_widget", {revision: 2, data: {text: "Conflict"}}).ok, false);
assert.equal(scope.sourceWidgets[0].data.text, "First");
assert.equal(event("update_widget", {revision: 3, data: {text: "Current"}}).ok, true);
assert.equal(scope.sourceWidgets[0].title, "Project");
assert.equal(scope.sourceWidgets[0].data.text, "Current");
assert.equal(scope.workspaceState.versions["id:project"].revision, 3);
assert.equal(JSON.parse(scope.present(JSON.stringify(snapshot))).stale, true);
assert.equal(event("dismiss_widget").ok, true);
assert.equal(scope.workspaceState.versions["id:project"].digest, "");
const next = {...snapshot, revision: 4, data: {text: "Reopened"}};
assert.equal(JSON.parse(scope.present(JSON.stringify(next))).dismissed, true);
assert.equal(event("spawn_widget", {...next, reopen: true}).ok, true);
assert.equal(scope.sourceWidgets[0].data.text, "Reopened");
scope.sourceWidgets = [];
scope.entries = [];
scope.workspaceState = Workspaces.initial();

scope.standaloneMode = true;
scope.taskState = Tasks.initial();
assert.equal(JSON.stringify(scope.showTasks()), JSON.stringify({ok: true, id: "jarvis_tasks", mounted: true}));
assert.equal(scope.sourceWidgets.filter(item => item.id === "jarvis_tasks").length, 1);
const stream = "a".repeat(32);
const empty = {schema_version: 1, stream_id: stream, cursor: 0, events: []};
assert.equal(JSON.parse(scope.taskEvents(JSON.stringify(empty))).ok, true);
assert.equal(scope.sourceWidgets.find(item => item.id === "jarvis_tasks").data.layout.children[0].text, "No tasks");
assert.equal(scope.setGeometry("jarvis_tasks", {x: 0.1, y: 0.2, w: 0.3, h: 0.4}), undefined);
assert.equal(scope.event(JSON.stringify({action: "pin_widget", id: "jarvis_tasks", payload: {pinned: true}})).ok, true);
const taskId = "agent:active";
const widgetId = "jtask_" + require("node:crypto").createHash("sha256").update(taskId).digest("hex").slice(0, 24);
function task(sequence, revision, state, message) {
    return {schema_version: 1, stream_id: stream, sequence, task_id: taskId, widget_id: widgetId,
        source: "agent", revision, generation: 1, state, terminal: state === "completed",
        title: "Active task", message, evidence: {verified: state === "completed",
            scope: state === "completed" ? "file_step_checks" : "none"},
        progress: null, updated_at: "2026-12-11T00:00:00Z"};
}
const running = task(1, 1, "running", "Working");
assert.equal(JSON.parse(scope.taskEvents(JSON.stringify({...empty, cursor: 1, events: [running]}))).mounted, true);
assert.equal(scope.sourceWidgets.length, 1);
let panel = scope.sourceWidgets[0];
assert.equal(panel.id, "jarvis_tasks");
assert.equal(panel.data.layout.children[0].text.includes("Working: Active task"), true);
assert.equal(JSON.stringify(panel.geometry), JSON.stringify({x: 0.1, y: 0.2, w: 0.3, h: 0.4}));
assert.equal(panel.pinned, true);
const priorData = JSON.stringify(panel.data);
assert.equal(JSON.parse(scope.taskEvents(JSON.stringify({...empty, cursor: 1, events: [running]}))).accepted, 0);
assert.equal(JSON.stringify(scope.sourceWidgets[0].data), priorData);
const completed = task(2, 2, "completed", "Done");
assert.equal(JSON.parse(scope.taskEvents(JSON.stringify({...empty, cursor: 2, events: [completed]}))).mounted, true);
panel = scope.sourceWidgets[0];
assert.equal(panel.data.layout.children[0].text.includes("Completed: Active task"), true);
assert.equal(JSON.stringify(panel.geometry), JSON.stringify({x: 0.1, y: 0.2, w: 0.3, h: 0.4}));
assert.equal(panel.pinned, true);
assert.equal(scope.event(JSON.stringify({action: "dismiss_widget", id: "jarvis_tasks"})).ok, true);
assert.equal(scope.sourceWidgets.length, 0);
assert.equal(JSON.parse(scope.taskEvents(JSON.stringify({...empty, cursor: 2, events: [completed]}))).mounted, false);
assert.equal(scope.sourceWidgets.length, 0);
assert.equal(JSON.stringify(scope.showTasks()), JSON.stringify({ok: true, id: "jarvis_tasks", mounted: true}));
assert.equal(scope.sourceWidgets.filter(item => item.id === "jarvis_tasks").length, 1);
assert.equal(scope.sourceWidgets.some(item => item.task), false);
''',
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stdout + result.stderr
