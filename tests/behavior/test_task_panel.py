"""Native task panel cache and revision contract."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = json.loads((ROOT / "contracts/task-event-v1.json").read_text())


def event(task_id, sequence, state="running", revision=1, message="Task update"):
    digest = hashlib.sha256(task_id.encode()).hexdigest()[:24]
    return {
        "schema_version": 1, "stream_id": "a" * 32, "sequence": sequence,
        "task_id": task_id, "widget_id": "jtask_" + digest, "source": "agent",
        "revision": revision, "generation": 1, "state": state,
        "terminal": state in CONTRACT["x-terminal-states"], "title": task_id,
        "message": message,
        "evidence": {"verified": state == "completed",
                     "scope": "file_step_checks" if state == "completed" else "none"},
        "progress": None, "updated_at": "2026-12-11T00:00:00Z",
    }


def test_native_panel_uses_valid_bounded_view_and_revision_fences():
    active = event("agent:active", 1)
    done = event("agent:done", 2, state="completed")
    updated = event("agent:active", 3, revision=2, message="Still working")
    conflict = dict(active, title="Conflicting same revision")
    stale = event("agent:active", 4, revision=1, message="Old revision")
    more = [event(f"agent:extra-{i}", i + 5) for i in range(25)]
    pending_conflict = event("agent:extra-24", 30, message="Conflicting deferred revision")
    script = r'''
const fs = require('fs'), vm = require('vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const context = {Contract:{contract:input.schema}};
const schemaContext = {};
vm.createContext(context); vm.createContext(schemaContext);
vm.runInContext(fs.readFileSync(input.reducer,'utf8').split('\n').filter(s=>!s.startsWith('.')).join('\n'),context);
vm.runInContext(fs.readFileSync(input.schemaModule,'utf8').split('\n').filter(s=>!s.startsWith('.')).join('\n'),schemaContext);
function check(value, message) { if (!value) throw Error(message); }
function batch(...events) { return {schema_version:1,stream_id:events[0].stream_id,
    cursor:Math.max(...events.map(e=>e.sequence)),events}; }
const initial=context.initial();
check(context.panel(initial).data.layout.children[0].text.includes('Waiting'),'initial panel claimed no tasks');
let result=context.apply([],initial,{schema_version:1,stream_id:'a'.repeat(32),cursor:0,events:[]},0);
check(context.panel(result.state).data.layout.children[0].text==='No tasks','valid empty snapshot not distinguished');
result=context.apply(result.items,result.state,batch(input.active,input.done),0);
let view=context.panel(result.state);
check(view.id==='jarvis_tasks' && view.kind==='view' && view.title==='Tasks','wrong stable view descriptor');
schemaContext.validate(view.data);
const children=view.data.layout.children;
check(children[0].text.startsWith('Working: agent:active') && children[1].text.includes('File-step checks passed'),
    'active-first text/status/evidence rows missing');
const rowId=children[0].id, firstRevision=view.revision;
result=context.apply(result.items,result.state,batch(input.active,input.done),1);
check(context.panel(result.state).revision===firstRevision,'duplicate snapshot changed panel revision');
let rejected=false;
try { context.apply(result.items,result.state,batch({...input.conflict,sequence:2}),2); } catch(e) { rejected=true; }
check(rejected,'same revision with different content accepted');
result=context.apply(result.items,result.state,batch(input.updated),3);
view=context.panel(result.state);
check(view.revision===firstRevision+1 && view.data.layout.children[0].text.includes('Still working'),
    'real update did not advance panel revision');
check(view.data.layout.children[0].id===rowId,'task row identity changed');
result=context.apply(result.items,result.state,batch(input.stale),4);
check(context.panel(result.state).revision===view.revision,'stale event changed panel data');
for (const task of input.more) result=context.apply(result.items,result.state,batch(task),5);
view=context.panel(result.state);
schemaContext.validate(view.data);
check(view.data.layout.children.length<=24,'panel exceeded view node bound');
let pendingRejected=false;
try { context.apply(result.items,result.state,batch(input.pendingConflict),6); } catch(e) { pendingRejected=true; }
check(pendingRejected,'deferred same-revision conflict overwrote cached data');
result=context.apply(result.items,result.state,{schema_version:1,stream_id:'a'.repeat(32),
    cursor:30,events:[],projection_errors:['RuntimeError']},6);
view=context.panel(result.state);
check(view.data.layout.children[0].text.includes('Some tasks unavailable'),'projection warning omitted');
schemaContext.validate(view.data);
process.stdout.write('passed');
'''
    payload = {
        "schema": CONTRACT, "active": active, "done": done, "updated": updated,
        "conflict": conflict, "stale": stale, "more": more, "pendingConflict": pending_conflict,
        "reducer": str(ROOT / "widgets/TaskEvents.js"),
        "schemaModule": str(ROOT / "shell/ViewSchema.js"),
    }
    result = subprocess.run(["node", "-e", script], input=json.dumps(payload), text=True,
                            capture_output=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "passed"


def test_snapshot_includes_unseen_task_even_when_its_sequence_is_older_than_cursor():
    recent = event("agent:recent", 10)
    older = event("agent:older", 5)
    script = r'''
const fs = require('fs'), vm = require('vm');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const context = {Contract:{contract:input.schema}};
vm.createContext(context);
vm.runInContext(fs.readFileSync(input.reducer,'utf8').split('\n').filter(s=>!s.startsWith('.')).join('\n'),context);
const batch = {schema_version:1,stream_id:input.recent.stream_id,cursor:10,events:[input.older,input.recent]};
const first = context.apply([],context.initial(),
    {schema_version:1,stream_id:input.recent.stream_id,cursor:10,events:[input.recent]},0);
const next = context.apply(first.items,first.state,batch,1);
if (!next.items.some(item=>item.task && item.task.task_id===input.older.task_id))
    throw Error("authoritative snapshot dropped a current task with an older event sequence");
if (next.accepted !== 1) throw Error("older unseen task was not admitted exactly once");
process.stdout.write("passed");
'''
    payload = {
        "schema": CONTRACT, "recent": recent, "older": older,
        "reducer": str(ROOT / "widgets/TaskEvents.js"),
    }
    result = subprocess.run(["node", "-e", script], input=json.dumps(payload), text=True,
                            capture_output=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "passed"
