.pragma library
.import "TaskEventContract.js" as Contract

function check(value, schema) {
    if (schema.anyOf) {
        for (const option of schema.anyOf) { try { check(value, option); return; } catch (e) {} }
        throw Error("Task value does not match the contract");
    }
    const type = schema.type;
    if ((type === "object" && (!value || typeof value !== "object" || Array.isArray(value))) ||
        (type === "string" && typeof value !== "string") ||
        (type === "integer" && !Number.isSafeInteger(value)) ||
        (type === "boolean" && typeof value !== "boolean") ||
        (type === "null" && value !== null)) throw Error("Invalid task field type");
    if (schema.const !== undefined && value !== schema.const) throw Error("Unsupported task schema");
    if (schema.enum && schema.enum.indexOf(value) === -1) throw Error("Unsupported task field value");
    if (type === "string") {
        const length = Array.from(value).length;
        if ((schema.minLength !== undefined && length < schema.minLength) ||
            (schema.maxLength !== undefined && length > schema.maxLength) ||
            (schema.pattern && !new RegExp(schema.pattern).test(value))) throw Error("Invalid task text");
    }
    if (type === "integer" && ((schema.minimum !== undefined && value < schema.minimum) ||
                              (schema.maximum !== undefined && value > schema.maximum))) throw Error("Invalid task counter");
    if (type === "object") {
        (schema.required || []).forEach(key => { if (!Object.prototype.hasOwnProperty.call(value, key)) throw Error("Missing task field"); });
        Object.keys(value).forEach(key => {
            if (!schema.properties[key]) { if (schema.additionalProperties === false) throw Error("Unexpected task field"); }
            else check(value[key], schema.properties[key]);
        });
    }
}

function validate(event) {
    check(event, Contract.contract);
    if (event.terminal !== (Contract.contract["x-terminal-states"].indexOf(event.state) !== -1)) throw Error("Invalid task terminal flag");
    if (event.progress && event.progress.completed > event.progress.total) throw Error("Invalid task progress");
    if (event.evidence.verified !== (event.state === Contract.contract["x-verified-state"])) throw Error("Task success requires evidence");
    if (event.evidence.verified && Contract.contract["x-verified-scopes"].indexOf(event.evidence.scope) === -1) throw Error("Invalid verification scope");
    return event;
}
function stable(value) {
    if (Array.isArray(value)) return "[" + value.map(stable).join(",") + "]";
    if (value && typeof value === "object")
        return "{" + Object.keys(value).sort().map(key => JSON.stringify(key) + ":" + stable(value[key])).join(",") + "}";
    return JSON.stringify(value);
}

function initial() { return {stream_id: "", cursor: 0, hidden: {}, revisions: Object.create(null),
    pending: Object.create(null), latest: Object.create(null), panel_revision: 0,
    projection_errors: [], panel_data: panelData("", {}, [])}; }

function taskRow(event) {
    return {id: event.task_id, title: event.title, text: event.message, status: event.state,
        status_label: Contract.contract["x-state-labels"][event.state],
        evidence: {verified: event.evidence.verified, scope: event.evidence.scope,
            label: Contract.contract["x-evidence-labels"][event.evidence.scope]}};
}

function nodeId(sourceId, used) {
    let a = 2166136261, b = 5381;
    for (let i = 0; i < sourceId.length; i++) {
        a = Math.imul(a ^ sourceId.charCodeAt(i), 16777619) >>> 0;
        b = (Math.imul(b, 33) ^ sourceId.charCodeAt(i)) >>> 0;
    }
    const base = "task_" + a.toString(16) + b.toString(16);
    let id = base, suffix = 1;
    while (used[id]) id = base + "_" + suffix++;
    used[id] = true;
    return id;
}

function panelData(streamId, latest, projectionErrors) {
    const entries = Object.keys(latest).map(id => latest[id])
        .sort((a, b) => Number(a.terminal) - Number(b.terminal) ||
            b.sequence - a.sequence || a.row.id.localeCompare(b.row.id)).slice(0, 24);
    const used = {};
    const children = entries.map(item => ({type: "text", id: nodeId(item.row.id, used),
        text: item.row.status_label + ": " + item.row.title + "\n" + item.row.text +
            "\n" + item.row.evidence.label}));
    if (projectionErrors && projectionErrors.length)
        children.unshift({type: "text", id: "tasks_warning", text: "Some tasks unavailable; last known rows retained"});
    if (!children.length) children.push({type: "text", id: streamId ? "tasks_empty" : "tasks_waiting",
        text: streamId ? "No tasks" : "Waiting for an authoritative task snapshot"});
    return {layout: {type: "column", children: children}};
}

function trimLatest(latest) {
    const keys = Object.keys(latest).sort((a, b) =>
        Number(latest[a].terminal) - Number(latest[b].terminal) ||
        latest[b].sequence - latest[a].sequence || a.localeCompare(b));
    keys.slice(24).forEach(id => { delete latest[id]; });
}

function refreshPanel(state) {
    const data = panelData(state.stream_id, state.latest, state.projection_errors);
    if (JSON.stringify(data) !== JSON.stringify(state.panel_data)) {
        if (state.panel_revision === Number.MAX_SAFE_INTEGER) throw Error("Task panel revision exhausted");
        state.panel_data = data;
        state.panel_revision++;
    }
}


function panel(state) {
    return {id: "jarvis_tasks", kind: "view", title: "Tasks",
        data: state.panel_data, revision: state.panel_revision};
}

function restore(state, events, panelRevision, projectionErrors) {
    if (!Array.isArray(events) || events.length > 24 ||
        !Array.isArray(projectionErrors || []) || (projectionErrors || []).length > 5 ||
        (projectionErrors || []).some(error => typeof error !== "string" || error.length > 160))
        throw Error("Invalid saved task cache");
    const latest = Object.create(null);
    events.forEach(event => {
        validate(event);
        if (event.stream_id !== state.stream_id || event.sequence > state.cursor ||
            latest[event.task_id]) throw Error("Invalid saved task cache identity");
        const record = {revision: event.revision, generation: event.generation, terminal: event.terminal,
            sequence: event.sequence, widget_id: event.widget_id, event_json: stable(event)};
        const old = state.revisions[event.task_id];
        if (old && (old.revision !== event.revision ||
            (old.event_json !== undefined && old.event_json !== record.event_json)))
            throw Error("Conflicting saved task revision");
        state.revisions[event.task_id] = record;
        latest[event.task_id] = {revision: event.revision, generation: event.generation,
            terminal: event.terminal, sequence: event.sequence, widget_id: event.widget_id,
            row: taskRow(event), event_json: record.event_json};
    });
    if (panelRevision !== undefined && (!Number.isSafeInteger(panelRevision) || panelRevision < 0))
        throw Error("Invalid saved task panel revision");
    state.latest = latest;
    state.projection_errors = projectionErrors || [];
    state.panel_data = panelData(state.stream_id, latest, state.projection_errors);
    if (panelRevision !== undefined) state.panel_revision = panelRevision;
    return state;
}


function hide(state, id) {
    const key = Object.keys(state.revisions).find(key => state.revisions[key].widget_id === id);
    const generation = key ? state.revisions[key].generation : 1;
    return Object.assign({}, state, {hidden: Object.assign({}, state.hidden, {[id]: generation})});
}

function apply(items, state, batch, now) {
    if (!batch || batch.schema_version !== 1 || !/^[a-f0-9]{32}$/.test(batch.stream_id || "") ||
        !Number.isSafeInteger(batch.cursor) || batch.cursor < 0 || !Array.isArray(batch.events) || batch.events.length > 24 ||
        !Array.isArray(batch.projection_errors || []) || (batch.projection_errors || []).length > 5 ||
        (batch.projection_errors || []).some(error => typeof error !== "string" || error.length > 160))
        throw Error("Invalid task snapshot");
    batch.events.forEach(event => {
        validate(event);
        if (event.stream_id !== batch.stream_id || event.sequence > batch.cursor) throw Error("Task snapshot identity mismatch");
    });
    if (state.stream_id && state.stream_id !== batch.stream_id) {
        const revision = state.panel_revision || 0;
        state = Object.assign(initial(), {hidden: state.hidden, panel_revision: revision});
        items = items.filter(item => !item.task);
        refreshPanel(state);
    }
    if (batch.cursor < state.cursor) return {items: items, state: state, accepted: 0};
    const next = Object.assign({}, state, {stream_id: batch.stream_id,
        cursor: batch.cursor, revisions: Object.assign(Object.create(null), state.revisions),
        hidden: Object.assign({}, state.hidden), pending: Object.create(null),
        latest: Object.assign(Object.create(null), state.latest), projection_errors: batch.projection_errors || []});
    if (!batch.events.length && !next.projection_errors.length) next.latest = Object.create(null);
    let copy = items.slice(), accepted = 0;
    batch.events.slice().sort((a, b) => a.sequence - b.sequence).forEach(event => {
        const old = next.revisions[event.task_id], cached = next.latest[event.task_id];
        const known = old || cached;
        if (known && event.revision === known.revision) {
            if (known.event_json !== undefined && known.event_json !== stable(event))
                throw Error("Conflicting task revision");
            if (!state.pending[event.task_id]) return;
        }
        if (known && (event.revision < known.revision || event.generation < known.generation ||
                    (known.terminal && event.generation === known.generation))) return;
        // The batch is an authoritative snapshot; its global cursor does not prove this task was delivered earlier.
        const eventJson = stable(event);
        next.latest[event.task_id] = {revision: event.revision, generation: event.generation,
            terminal: event.terminal, sequence: event.sequence, widget_id: event.widget_id,
            row: taskRow(event), event_json: eventJson};
        trimLatest(next.latest);
        const existing = copy.find(item => item.id === event.widget_id);
        if (existing && (!existing.task || existing.task.task_id !== event.task_id)) throw Error("Task card identity collision");
        const hidden = next.hidden[event.widget_id] !== undefined && event.generation <= next.hidden[event.widget_id];
        next.revisions[event.task_id] = {revision: event.revision, generation: event.generation, terminal: event.terminal,
            sequence: event.sequence, widget_id: event.widget_id, event_json: eventJson};
        if (!hidden && !existing && copy.length >= 24) { next.pending[event.task_id] = event.sequence; return; }
        if (hidden) return;
        delete next.hidden[event.widget_id];
        const widget = {id: event.widget_id, kind: "task", title: event.title,
            data: {text: event.message, state: event.state,
                   label: Contract.contract["x-state-labels"][event.state],
                   evidence: Contract.contract["x-evidence-labels"][event.evidence.scope],
                   progress: event.progress}, task: event,
            floating: existing ? existing.floating : true, pinned: existing ? existing.pinned : false,
            expiresAt: event.terminal ? now + 120000 : 0};
        if (existing) copy = copy.map(item => item.id === widget.id ? widget : item);
        else copy.push(widget);
        accepted++;
    });
    refreshPanel(next);
    // A global cursor fences forgotten older events, so retained view metadata
    // remains bounded without resurrecting expired or dismissed cards.
    const keys = Object.keys(next.revisions).sort((a, b) => next.revisions[b].sequence - next.revisions[a].sequence);
    keys.slice(256).forEach(key => { delete next.revisions[key]; });
    const hidden = Object.keys(next.hidden);
    hidden.slice(0, Math.max(0, hidden.length - 256)).forEach(key => { delete next.hidden[key]; });
    return {items: copy, state: next, accepted: accepted};
}
