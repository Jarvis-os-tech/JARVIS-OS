"""Bounded, foreground-fenced AT-SPI window controls."""
from __future__ import annotations

import json
import re

from . import cap_native
from .execution_policy import STOP_CONTROLLER
from .tools import Result

CAPABILITIES = frozenset({
    'window.ui', 'window.controls', 'window.activate', 'window.caret',
    'window.control_focus', 'window.focus_editable', 'window.verify_editable',
    'window.delete', 'window.replace_sentence', 'window.select_item', 'window.select_text',
    'window.value', 'window.wait_event',
})
READ_ONLY = frozenset({'window.ui', 'window.controls', 'window.wait_event'})
_ADDRESS = re.compile(r'0x[0-9a-fA-F]{1,16}\Z')
_CONTROL = re.compile(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,12}:[0-9a-f]{16}\Z')

_SCRIPT = r'''
import hashlib, json, re, subprocess, sys, time
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, GLib
p=json.loads(sys.argv[1]); address=p['target'].lower()

def active():
    raw=subprocess.run(['/usr/bin/hyprctl','-j','activewindow'],check=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=1.5,text=True).stdout
    win=json.loads(raw)
    if not isinstance(win,dict) or str(win.get('address','')).lower()!=address:
        raise RuntimeError('Target window is not the exact foreground window')
    pid=win.get('pid')
    if type(pid) is not int or pid<1: raise RuntimeError('Foreground window has no valid process identity')
    return pid
def foreground(pid):
    if active() != pid: raise RuntimeError('Foreground process changed during accessibility operation')

def children(node):
    try: return [node.get_child_at_index(i) for i in range(node.get_child_count())]
    except Exception: return []
def states(node):
    try: return {Atspi.StateType(s).value_nick for s in node.get_state_set().get_states()}
    except Exception: return set()
def role(node):
    try: return node.get_role_name() or 'unknown'
    except Exception: return 'unknown'
def name(node):
    try: return node.get_name() or ''
    except Exception: return ''
def actions(node):
    try: return [node.get_action_name(i) for i in range(min(node.get_n_actions(),32))]
    except Exception: return []
def editable(node):
    return 'editable' in states(node) or role(node).lower() in ('text','entry','password text')
def sensitive(node):
    s=states(node); r=role(node).lower(); n=name(node).lower()
    return ('protected' in s or 'password' in s or 'password' in r or
            bool(re.search(r'[\w.+-]+@[\w.-]+\.[a-z]{2,}',n)) or
            bool(re.search(r'(?<!\d)(?:\d[ -]?){10,}(?!\d)',n)) or
            any(x in n for x in ('password','passphrase','secret','credential','one-time code','security code','credit card','social security','api key','access token')))
def app_for(pid):
    for app in children(Atspi.get_desktop(0)):
        try:
            if app.get_process_id()==pid: return app
        except Exception: pass
    raise RuntimeError('Foreground application is not available through AT-SPI')
def tree(app):
    found=[]; stack=[(app,[0])]; seen=0
    while stack and seen<1800:
        node,path=stack.pop(); seen+=1; found.append((node,path))
        if len(path)<13:
            cs=children(node)
            for i in range(len(cs)-1,-1,-1): stack.append((cs[i],path+[i]))
    return found
def token(node,path):
    pathstr='.'.join(map(str,path)); raw=(pathstr+'|'+role(node)+'|'+name(node)).encode('utf-8','replace')
    return pathstr+':'+hashlib.sha256(raw).hexdigest()[:16]
def find(nodes,ident):
    if not isinstance(ident,str) or not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{1,3}){1,12}:[0-9a-f]{16}',ident): raise RuntimeError('Invalid control token')
    for node,path in nodes:
        if token(node,path)==ident: return node
    raise RuntimeError('Control token is stale; inspect the window again')
def listed(nodes):
    out=[]
    for node,path in nodes:
        s=states(node)
        if 'focusable' not in s: continue
        sec=sensitive(node); edit=editable(node)
        out.append({'control':token(node,path),'role':role(node),'label':'' if sec or edit else name(node)[:256],
                    'sensitive':bool(sec),'editable':bool(edit),'focused':'focused' in s,'enabled':'enabled' in s,'actions':actions(node)})
        if len(out)==256: break
    return out
def output(obj): print(json.dumps(obj,separators=(',',':')))

try:
    pid=active(); app=app_for(pid)
    if app.get_process_id()!=pid: raise RuntimeError('AT-SPI process identity changed')
    op=p['capability']; args=p['params']
    if op in ('window.focus_editable','window.verify_editable'):
        windows=[n for n in children(app) if 'active' in states(n)]
        if len(windows)!=1: raise RuntimeError('Cannot identify the active accessibility window')
        nodes=tree(windows[0])
    else:
        nodes=tree(app)
    if op in ('window.ui','window.controls'):
        foreground(pid); output({'verified':True,'controls':listed(nodes)})
    elif op=='window.wait_event':
        event=args['event']; seen=[]
        def on_event(evt,*unused):
            try:
                if evt.source.get_process_id()==pid: seen.append(True)
            except Exception: pass
        listener=Atspi.EventListener.new(on_event)
        listener.register(event); end=time.monotonic()+args['timeout_ms']/1000
        while not seen and time.monotonic()<end:
            foreground(pid); GLib.MainContext.default().iteration(False); time.sleep(.02)
        try: listener.deregister(event)
        except Exception: pass
        foreground(pid); output({'verified':bool(seen),'event':event,'received':bool(seen)})
    elif op in ('window.focus_editable','window.verify_editable'):
        def safe_field(node):
            flags=states(node)
            return ({'editable','focusable','enabled','showing'} <= flags
                    and 'read-only' not in flags and not sensitive(node))
        if op=='window.focus_editable':
            label=args['label']
            def field_words(value):
                return {w for w in re.findall(r'\w+',value.casefold())
                        if w not in ('the','a','an','text','input','box','field','bar')}
            requested=field_words(label)
            if not requested: raise RuntimeError('Name the editable field, not just its generic role')
            candidates=[(n,path,field_words(name(n))) for n,path in nodes if safe_field(n)]
            matches=[(n,path) for n,path,words in candidates if requested==words]
            if not matches:
                matches=[(n,path) for n,path,words in candidates if requested.issubset(words)]
            if len(matches)!=1: raise RuntimeError('Named field must match exactly one safe editable control')
            node,path=matches[0]
            foreground(pid)
            if 'focused' not in states(node) and not node.grab_focus():
                raise RuntimeError('Named editable field refused focus')
            deadline=time.monotonic()+.35
            while True:
                node.clear_cache()
                verified='focused' in states(node) and safe_field(node)
                if verified or time.monotonic() >= deadline: break
                time.sleep(.02)
            foreground(pid)
            if not verified: raise RuntimeError('Named editable field did not take focus')
            output({'verified':True,'control':token(node,path)})
        else:
            ident=args['control']; node=find(nodes,ident)
            if not safe_field(node) or 'focused' not in states(node):
                raise RuntimeError('The named editable field is no longer focused')
            foreground(pid); output({'verified':True,'control':ident})
    elif op in ('window.activate','window.control_focus','window.select_item','window.value'):
        ident=args.get('control',args.get('index')); node=find(nodes,ident)
        if sensitive(node): raise RuntimeError('Sensitive controls cannot be operated')
        if op=='window.activate':
            choices=actions(node)
            if args['action'] not in choices: raise RuntimeError('Named action is not available on this control')
            foreground(pid); accepted=node.do_action(choices.index(args['action'])); verified=False
        elif op=='window.control_focus':
            if editable(node): raise RuntimeError('Editable controls cannot be focused by this operation')
            foreground(pid); accepted=node.grab_focus(); verified=bool(accepted and 'focused' in states(node))
        elif op=='window.select_item':
            if args['child']>=len(children(node)): raise RuntimeError('Child index is outside the control')
            selection=node.get_selection_iface(); foreground(pid); accepted=selection.select_child(args['child'])
            try: verified=bool(accepted and selection.is_child_selected(args['child']))
            except Exception: verified=False
        else:
            if role(node).lower() not in ('slider','spin button','progress bar'): raise RuntimeError('Control is not an accessible range')
            value=node.get_value_iface(); desired=args['value']
            if desired<value.get_minimum_value() or desired>value.get_maximum_value(): raise RuntimeError('Value is outside the control range')
            foreground(pid); accepted=value.set_current_value(desired)
            try: verified=bool(accepted and abs(value.get_current_value()-desired)<1e-6)
            except Exception: verified=False
        foreground(pid); output({'verified':bool(verified),'control':ident,'operation':op})
    else:
        node=next((n for n,path in nodes if 'focused' in states(n) and editable(n)),None)
        if node is None or sensitive(node): raise RuntimeError('No safe focused editable control is available')
        text=node.get_text_iface(); count=text.get_character_count()
        if op=='window.caret':
            offset=args['offset']
            if offset>count: raise RuntimeError('Caret offset exceeds text length')
            foreground(pid); accepted=text.set_caret_offset(offset); verified=bool(accepted and text.get_caret_offset()==offset)
        elif op=='window.select_text':
            start,end=args['start'],args['end']
            if start>end or end>count: raise RuntimeError('Text selection is outside the current text')
            foreground(pid); accepted=text.set_selection(0,start,end)
            try: verified=bool(accepted and text.get_selection(0)==(start,end))
            except Exception: verified=False
        else:
            contents=text.get_text(0,count)
            if op=='window.replace_sentence':
                spans=list(re.finditer(r'[^.!?\n]+(?:[.!?]+|$)',contents)); i=args['index']-1
                if i<0 or i>=len(spans): raise RuntimeError('Sentence index is outside the current text')
                start,end=spans[i].span(); replacement=args['text']
            elif op=='window.delete':
                caret=text.get_caret_offset(); unit=args['unit']
                if unit=='selection':
                    if text.get_n_selections()==0: raise RuntimeError('There is no selected text')
                    start,end=text.get_selection(0)
                elif unit=='word':
                    start=caret
                    while start>0 and contents[start-1].isalnum(): start-=1
                    end=caret
                    while end<count and contents[end].isalnum(): end+=1
                else:
                    delimiter='\n' if unit=='line' else '\n\n'
                    pos=contents.rfind(delimiter,0,caret)
                    start=0 if pos<0 else pos+len(delimiter)
                    endpos=contents.find(delimiter,caret)
                    end=count if endpos<0 else endpos
                replacement=''
            else: raise RuntimeError('Unsupported accessibility operation')
            expected=contents[:start]+replacement+contents[end:]
            foreground(pid); accepted=node.get_editable_text_iface().set_text_contents(expected)
            verify_text=node.get_text_iface(); verified=bool(accepted and verify_text.get_text(0,verify_text.get_character_count())==expected)
        foreground(pid); output({'verified':bool(verified),'operation':op})
except Exception as exc:
    msg=str(exc) if isinstance(exc,RuntimeError) else 'Accessibility operation failed'
    output({'error':msg[:300]})
'''


def _validate(capability: str, target: str, params: dict) -> None:
    if capability not in CAPABILITIES or not isinstance(params, dict):
        raise ValueError('Invalid accessibility capability arguments')
    if not isinstance(target, str) or not _ADDRESS.fullmatch(target):
        raise ValueError('Window target must be an exact compositor address')
    shapes: dict[str, dict[str, type]] = {
        'window.ui': {}, 'window.controls': {},
        'window.activate': {'control': str, 'action': str},
        'window.caret': {'offset': int}, 'window.control_focus': {'index': str},
        'window.focus_editable': {'label': str}, 'window.verify_editable': {'control': str},
        'window.delete': {'unit': str}, 'window.replace_sentence': {'index': int, 'text': str},
        'window.select_item': {'control': str, 'child': int},
        'window.select_text': {'start': int, 'end': int},
        'window.value': {'control': str, 'value': int},
        'window.wait_event': {'event': str, 'timeout_ms': int},
    }
    expected = shapes[capability]
    if set(params) != set(expected): raise ValueError(f'Invalid parameters for {capability}')
    for key, kind in expected.items():
        if not isinstance(params[key], kind) or (kind is int and type(params[key]) is not int):
            raise ValueError(f'Invalid {key} for {capability}')
    if capability == 'window.activate' and (not params['action'] or len(params['action']) > 128 or '\n' in params['action'] or '\r' in params['action']):
        raise ValueError('Invalid accessibility action')
    if capability in ('window.activate', 'window.select_item', 'window.value', 'window.verify_editable') and not _CONTROL.fullmatch(params['control']):
        raise ValueError('Invalid control token')
    if capability == 'window.control_focus' and not _CONTROL.fullmatch(params['index']):
        raise ValueError('Invalid control token')
    if capability == 'window.focus_editable' and (
            not params['label'].strip() or len(params['label']) > 128 or not params['label'].isprintable()):
        raise ValueError('Editable field label must contain 1 to 128 printable characters')
    bounds = {'offset': (0, 65536), 'start': (0, 65536), 'end': (0, 65536), 'index': (1, 65536),
              'child': (0, 65535), 'value': (-1000000, 1000000), 'timeout_ms': (1, 60000)}
    for key, (low, high) in bounds.items():
        if key in params and not low <= params[key] <= high: raise ValueError(f'{key} is outside the allowed range')
    if capability == 'window.delete' and params['unit'] not in ('selection', 'word', 'line', 'paragraph'):
        raise ValueError('Invalid deletion unit')
    if capability == 'window.wait_event' and params['event'] not in ('object:state-changed', 'object:children-changed', 'object:text-changed', 'object:selection-changed'):
        raise ValueError('Invalid accessibility event')
    if capability == 'window.replace_sentence' and (not params['text'] or len(params['text']) > 32768):
        raise ValueError('Replacement text must contain 1 to 32768 characters')


def execute(executor, capability: str, target: str, params: dict) -> Result:
    try:
        _validate(capability, target, params)
        if capability not in READ_ONLY and STOP_CONTROLLER.stopped:
            raise ValueError(f'emergency_stop: accessibility action aborted ({STOP_CONTROLLER.reason or "stopped"})')
        payload = json.dumps({'capability': capability, 'target': target, 'params': params}, ensure_ascii=True, separators=(',', ':'))
        raw = cap_native.run(['/usr/bin/python3', '-I', '-c', _SCRIPT, payload],
                             timeout=65 if capability == 'window.wait_event' else 6, limit=32000)
        response = json.loads(raw)
        if not isinstance(response, dict): raise TypeError('Accessibility adapter returned invalid data')
        if 'error' in response: raise ValueError(str(response['error']))
        return Result(True, json.dumps(response, separators=(',', ':')))
    except (OSError, ValueError, TimeoutError, json.JSONDecodeError, TypeError, KeyError) as exc:
        return Result(False, str(exc))
