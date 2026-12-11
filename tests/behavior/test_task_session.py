"""Task panel snapshots survive native session encode/decode."""
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = json.loads((ROOT / "contracts/task-event-v1.json").read_text())


def test_session_round_trip_preserves_task_revision_conflicts():
    event = {
        "schema_version": 1, "stream_id": "a" * 32, "sequence": 1,
        "task_id": "agent:session", "widget_id": "jtask_" + hashlib.sha256(b"agent:session").hexdigest()[:24],
        "source": "agent", "revision": 1, "generation": 1, "state": "running",
        "terminal": False, "title": "Persisted task", "message": "Still running",
        "evidence": {"verified": False, "scope": "none"}, "progress": None,
        "updated_at": "2026-12-11T00:00:00Z",
    }
    script = r'''
const fs = require('fs'), vm = require('vm');
const input = JSON.parse(fs.readFileSync(0,'utf8'));
const context = {Contract:{contract:input.schema},
    Widgets:{kinds:[],validate:x=>x,compatibleDraft:(data,values)=>values},
    Workspaces:{sections:[]}};
vm.createContext(context);
vm.runInContext(fs.readFileSync(input.reducer,'utf8').split('\n').filter(s=>!s.startsWith('.')).join('\n'),context);
context.Tasks={initial:context.initial,apply:context.apply,restore:context.restore,validate:context.validate,stable:context.stable};
vm.runInContext(fs.readFileSync(input.session,'utf8').split('\n').filter(s=>!s.startsWith('.')).join('\n'),context);
function check(value,message) { if (!value) throw Error(message); }
const snapshot={schema_version:1,stream_id:input.event.stream_id,cursor:1,events:[input.event]};
const first=context.apply([],context.initial(),snapshot,0);
const workspace={groups:{},dismissed:{},versions:{}};
const encoded=context.encode(first.items,workspace,{},first.state);
const restored=context.decode(encoded,1).tasks;
check(context.panel(restored).revision===context.panel(first.state).revision,'panel revision was lost');
check(context.panel(restored).data.layout.children[0].text.includes('Still running'),'latest panel row was lost');
const replay=context.apply([],restored,snapshot,2);
check(replay.accepted===0,'exact replay changed after restore');
const conflicting={...input.event,title:'Different title'};
let rejected=false;
try { context.apply([],restored,{...snapshot,events:[conflicting]},3); } catch(e) { rejected=true; }
check(rejected,'same-revision conflict was forgotten after restore');
const corrupt=JSON.parse(encoded);
corrupt.tasks.revisions[input.event.task_id].event_json='{}';
rejected=false;
try { context.decode(JSON.stringify(corrupt),1); } catch(e) { rejected=true; }
check(rejected,'invalid persisted event fingerprint accepted');
process.stdout.write('passed');
'''
    payload = {
        "schema": CONTRACT, "event": event,
        "reducer": str(ROOT / "widgets/TaskEvents.js"),
        "session": str(ROOT / "widgets/SessionModel.js"),
    }
    result = subprocess.run(["node", "-e", script], input=json.dumps(payload), text=True,
                            capture_output=True, timeout=10, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "passed"
