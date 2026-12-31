r"""OpenUI Lang streaming parser (standalone, no external deps).

OpenUI Lang wire format (minimal, streaming-tolerant subset):
    root = Stack([header, content])
    header = CardHeader("Hello")
    content = TextContent("World")

Grammar:
    stmt   := NAME '=' expr NEWLINE
    expr   := component_call | array | reference | string | number | bool
    component_call := NAME '(' args ')'
    args   := arg (',' arg)*
    arg    := keyword | expr
    keyword := NAME '=' expr
    array  := '[' (expr (',' expr)*)? ']'
    reference := NAME
    string := '"..."' | "'...'"
    number := -?\d+(\.\d+)?
    bool   := true | false

Streaming: feed() accumulates incoming text in an internal buffer and re-parses
it, tolerating trailing incomplete statements, unclosed quotes, and unclosed
brackets so forward references resolve as soon as both sides arrive. Call
reset() on barge-in or turn cancellation to clear the buffer cleanly.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_ESCAPE_RE = re.compile(r'\\(["\'ntr\\])')
_ESCAPE_MAP = {'"': '"', "'": "'", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


@dataclass
class Node:
    """A parsed OpenUI Lang element."""
    type: str                       # component name, 'ref', 'literal', or 'array'
    name: str | None = None      # for refs: identifier; for literals: string form
    props: dict = field(default_factory=dict)
    children: list = field(default_factory=list)
    line: int = 0
    col: int = 0
    value: Any = None               # for literals: typed Python str/int/float/bool


@dataclass
class ParseResult:
    root: Node | None = None
    elements: dict = field(default_factory=dict)   # statement name -> Node
    statements: list = field(default_factory=list)  # ordered unique statement names
    incomplete: bool = False
    errors: list = field(default_factory=list)


class _Tok:
    __slots__ = ("col", "kind", "line", "value")

    def __init__(self, kind: str, value: str, line: int, col: int):
        self.kind = kind
        self.value = value
        self.line = line
        self.col = col


class _Tokenizer:
    WHITESPACE = re.compile(r"[ \t\r\f]+")
    NEWLINE = re.compile(r"\n")
    NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    STRING = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')
    NUMBER = re.compile(r"-?\d+(?:\.\d+)?")
    OP = re.compile(r"[=\(\)\[\],]")

    def __init__(self, text: str):
        self.text = text
        self.pos = 0
        self.line = 1
        self.col = 1
        self.unterminated_string = False
        self.errors: list[str] = []

    def tokenize(self) -> list[_Tok]:
        toks: list[_Tok] = []
        n = len(self.text)
        while self.pos < n:
            m = self.WHITESPACE.match(self.text, self.pos)
            if m:
                self.pos = m.end()
                self.col += len(m.group(0))
                continue
            m = self.NEWLINE.match(self.text, self.pos)
            if m:
                tok_line, tok_col = self.line, self.col
                self.pos = m.end()
                self.line += 1
                self.col = 1
                toks.append(_Tok("NEWLINE", "\n", tok_line, tok_col))
                continue
            ch = self.text[self.pos]
            if ch in ('"', "'"):
                m = self.STRING.match(self.text, self.pos)
                if not m:
                    self.unterminated_string = True
                    break
                val = m.group(0)
                tok_line, tok_col = self.line, self.col
                self.pos = m.end()
                self._advance(val)
                toks.append(_Tok("STRING", val, tok_line, tok_col))
                continue
            matched = False
            for regex, kind in (
                (self.NUMBER, "NUMBER"),
                (self.NAME, "NAME"),
                (self.OP, "OP"),
            ):
                m = regex.match(self.text, self.pos)
                if m:
                    val = m.group(0)
                    tok_line, tok_col = self.line, self.col
                    self.pos = m.end()
                    self._advance(val)
                    toks.append(_Tok(kind, val, tok_line, tok_col))
                    matched = True
                    break
            if not matched:
                self.errors.append(f"Unexpected character {ch!r} at {self.line}:{self.col}")
                self.pos += 1
                self.col += 1
        return toks

    def _advance(self, val: str) -> None:
        nl = val.count("\n")
        if nl:
            self.line += nl
            self.col = len(val) - val.rfind("\n")
        else:
            self.col += len(val)


class Parser:
    """OpenUI Lang parser with stateful streaming accumulation."""

    def __init__(self, root_name: str = "root"):
        self.root_name = root_name
        self._buffer: str = ""

    def reset(self) -> None:
        """Clear accumulated stream buffer (e.g., on barge-in or new turn)."""
        self._buffer = ""

    def feed(self, chunk: str) -> ParseResult:
        """Append a text chunk and parse the accumulated stream so far."""
        if len(self._buffer.encode()) + len(chunk.encode()) > 16_000:
            raise ValueError("OpenUI source exceeds 16 KiB")
        self._buffer += chunk
        return self.parse(self._buffer)

    def parse(self, text: str) -> ParseResult:
        """Parse full OpenUI Lang text without modifying the stream buffer."""
        if len(text.encode()) > 16_000:
            raise ValueError("OpenUI source exceeds 16 KiB")
        if re.search(r'<\s*/?\s*[a-z][^>]*>|\b(?:javascript\s*:|import\s+QtQuick|Qt\.createQmlObject|function\s*\w*\s*\()', text, re.IGNORECASE):
            raise ValueError("Markup and executable UI source are not allowed")
        tokenizer = _Tokenizer(text)
        toks = tokenizer.tokenize()
        res = self._parse_tokens(toks, trailing_incomplete=tokenizer.unterminated_string)
        if tokenizer.errors:
            res.errors = tokenizer.errors + res.errors
        return res

    def _skip_to_newline(self, toks: list[_Tok], i: int) -> int:
        n = len(toks)
        while i < n and toks[i].kind != "NEWLINE":
            i += 1
        return i + 1 if i < n else n

    def _parse_tokens(self, toks: list[_Tok], *, trailing_incomplete: bool = False) -> ParseResult:
        res = ParseResult()
        i = 0
        n = len(toks)
        while i < n:
            tok = toks[i]
            if tok.kind == "NEWLINE":
                i += 1
                continue
            if tok.kind != "NAME":
                if trailing_incomplete and i == n - 1:
                    res.incomplete = True
                    break
                res.errors.append(f"Expected statement name at {tok.line}:{tok.col}, got {tok.value!r}")
                i = self._skip_to_newline(toks, i)
                continue
            name = tok.value
            line, col = tok.line, tok.col
            if i + 1 >= n:
                res.incomplete = True
                break
            if not (toks[i + 1].kind == "OP" and toks[i + 1].value == "="):
                if trailing_incomplete and self._is_last_line(toks, i):
                    res.incomplete = True
                    break
                res.errors.append(f"Expected '=' after {name!r} at {line}:{col}")
                i = self._skip_to_newline(toks, i)
                continue
            i += 2
            expr, next_i, ok, eof = self._parse_expr(toks, i)
            if not ok:
                if eof or trailing_incomplete:
                    res.incomplete = True
                    break
                res.errors.append(f"Invalid expression for {name!r} at {line}:{col}")
                i = self._skip_to_newline(toks, i)
                continue
            i = next_i
            assert expr is not None
            node = Node(
                type=expr.type,
                name=expr.name,
                props=expr.props,
                children=expr.children,
                line=line,
                col=col,
                value=expr.value,
            )
            if name not in res.elements:
                res.statements.append(name)
            res.elements[name] = node
            if i < n and toks[i].kind == "NEWLINE":
                i += 1
            elif i < n:
                res.errors.append(f"Expected newline after statement {name!r} at {toks[i].line}:{toks[i].col}")
                i = self._skip_to_newline(toks, i)
        if trailing_incomplete:
            res.incomplete = True
        if self.root_name in res.elements:
            res.root = res.elements[self.root_name]
        elif res.elements:
            res.root = res.elements[res.statements[-1]]
        return res

    @staticmethod
    def _is_last_line(toks: list[_Tok], i: int) -> bool:
        return all(t.kind != "NEWLINE" for t in toks[i:])

    def _parse_expr(self, toks: list[_Tok], i: int) -> tuple[Node | None, int, bool, bool]:
        if i >= len(toks):
            return None, i, False, True
        tok = toks[i]
        if tok.kind == "NEWLINE":
            return None, i, False, False
        if tok.kind == "STRING":
            text = self._unescape(tok.value)
            return Node(type="literal", name=text, value=text, line=tok.line, col=tok.col), i + 1, True, False
        if tok.kind == "NUMBER":
            val: Any = float(tok.value) if "." in tok.value else int(tok.value)
            return Node(type="literal", name=tok.value, value=val, line=tok.line, col=tok.col), i + 1, True, False
        if tok.kind == "NAME" and tok.value in ("true", "false"):
            bval = tok.value == "true"
            return Node(type="literal", name=tok.value, value=bval, line=tok.line, col=tok.col), i + 1, True, False
        if tok.kind == "NAME":
            name = tok.value
            line, col = tok.line, tok.col
            if i + 1 < len(toks) and toks[i + 1].kind == "OP" and toks[i + 1].value == "(":
                return self._parse_component_call(toks, i + 1, name, line, col)
            return Node(type="ref", name=name, line=line, col=col), i + 1, True, False
        if tok.kind == "OP" and tok.value == "[":
            return self._parse_array(toks, i)
        return None, i, False, False

    def _parse_component_call(self, toks: list[_Tok], i: int, name: str, line: int, col: int):
        i += 1
        props: dict[str, Node] = {}
        children: list[Node] = []
        while i < len(toks):
            tok = toks[i]
            if tok.kind == "NEWLINE":
                i += 1
                continue
            if tok.kind == "OP" and tok.value == ")":
                return Node(type=name, props=props, children=children, line=line, col=col), i + 1, True, False
            if tok.kind == "OP" and tok.value == ",":
                i += 1
                continue
            arg, i, ok, eof = self._parse_arg(toks, i)
            if not ok:
                return None, i, False, eof
            if isinstance(arg, tuple) and arg[0] == "kw":
                props[arg[1]] = arg[2]
            else:
                children.append(arg)
        return None, i, False, True

    def _parse_arg(self, toks: list[_Tok], i: int):
        if i >= len(toks):
            return None, i, False, True
        tok = toks[i]
        if (tok.kind == "NAME" and i + 1 < len(toks)
                and toks[i + 1].kind == "OP" and toks[i + 1].value == "="):
            key = tok.value
            i += 2
            val, i, ok, eof = self._parse_expr(toks, i)
            if not ok:
                return None, i, False, eof
            return ("kw", key, val), i, True, False
        return self._parse_expr(toks, i)

    def _parse_array(self, toks: list[_Tok], i: int):
        line, col = toks[i].line, toks[i].col
        i += 1
        items: list[Node] = []
        while i < len(toks):
            tok = toks[i]
            if tok.kind == "NEWLINE":
                i += 1
                continue
            if tok.kind == "OP" and tok.value == "]":
                return Node(type="array", children=items, line=line, col=col), i + 1, True, False
            if tok.kind == "OP" and tok.value == ",":
                i += 1
                continue
            item, i, ok, eof = self._parse_expr(toks, i)
            if not ok:
                return None, i, False, eof
            assert item is not None
            items.append(item)
        return None, i, False, True

    @staticmethod
    def _unescape(s: str) -> str:
        if len(s) >= 2 and s[0] in ('"', "'") and s[-1] == s[0]:
            inner = s[1:-1]
        else:
            inner = s
        return _ESCAPE_RE.sub(lambda m: _ESCAPE_MAP[m.group(1)], inner)
