"""Heuristic, read-only detection of doubled-query URL builders.

``find_doubled_queries(source)`` accepts JavaScript or HTML and returns
human-readable findings with line numbers. It analyzes inline JavaScript and
event handlers, not external scripts or JSON script elements. This is a
best-effort heuristic rather than a full JavaScript parser: dynamic property
names, lexical scope, interprocedural data flow and arbitrary sanitizers are
outside its scope, so findings should be reviewed.
"""

from dataclasses import dataclass
from html.parser import HTMLParser
import re
from urllib.parse import unquote


_DOUBLE_VIEW = re.compile(r"\?view=[^?#\s\"']*\?view=", re.IGNORECASE)
_IDENT = re.compile(r"[A-Za-z_$][\w$]*")
_JS_TYPES = {
    "", "module", "text/javascript", "application/javascript",
    "text/ecmascript", "application/ecmascript",
}


def _decode(value):
    """Decode common JavaScript and URL encodings without executing code."""
    def escape(match):
        text = match.group(1)
        if text.startswith("x"):
            return chr(int(text[1:], 16))
        if text.startswith("u"):
            return chr(int(text[1:].strip("{}"), 16))
        return {"n": "\n", "r": "\r", "t": "\t"}.get(text, text)

    value = re.sub(
        r"\\(x[0-9a-fA-F]{2}|u(?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]{1,6}\})|.)",
        escape, value,
    )
    for _ in range(3):
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    return value


@dataclass
class Token:
    kind: str
    value: str
    line: int


def _tokens(source, start_line=1):
    """Tokenize the subset needed by the analyzer, including template holes."""
    tokens = []
    i, line, n = 0, start_line, len(source)

    def emit(kind, value, at):
        tokens.append(Token(kind, value, at))

    def template(pos, current_line):
        emit("op", "(", current_line)
        piece, piece_line = [], current_line
        while pos < n:
            ch = source[pos]
            if ch == "\\" and pos + 1 < n:
                piece.append(source[pos:pos + 2])
                current_line += source[pos:pos + 2].count("\n")
                pos += 2
            elif ch == "`":
                emit("str", _decode("".join(piece)), piece_line)
                emit("op", ")", current_line)
                return pos + 1, current_line
            elif source.startswith("${", pos):
                emit("str", _decode("".join(piece)), piece_line)
                emit("op", "+", current_line)
                emit("op", "(", current_line)
                pos, current_line = scan(pos + 2, current_line, True)
                emit("op", ")", current_line)
                emit("op", "+", current_line)
                piece, piece_line = [], current_line
            else:
                piece.append(ch)
                current_line += ch == "\n"
                pos += 1
        emit("str", _decode("".join(piece)), piece_line)
        emit("op", ")", current_line)
        return pos, current_line

    def scan(pos, current_line, interpolation=False):
        depth = 0
        while pos < n:
            ch = source[pos]
            if interpolation and ch == "}" and depth == 0:
                return pos + 1, current_line
            if ch.isspace():
                current_line += ch == "\n"
                pos += 1
            elif source.startswith("//", pos):
                end = source.find("\n", pos)
                pos = n if end < 0 else end
            elif source.startswith("/*", pos):
                end = source.find("*/", pos + 2)
                end = n if end < 0 else end + 2
                current_line += source[pos:end].count("\n")
                pos = end
            elif ch in "'\"":
                quote, begin, at = ch, pos + 1, current_line
                pos += 1
                while pos < n:
                    if source[pos] == "\\" and pos + 1 < n:
                        current_line += source[pos:pos + 2].count("\n")
                        pos += 2
                    elif source[pos] == quote:
                        break
                    else:
                        current_line += source[pos] == "\n"
                        pos += 1
                emit("str", _decode(source[begin:pos]), at)
                pos += pos < n
            elif ch == "`":
                pos, current_line = template(pos + 1, current_line)
            elif ch == "/" and (not tokens or tokens[-1].value in
                                ("(", "=", ",", ":", "return", "=>")):
                # Regex literals are opaque; their contents are not code.
                begin, at = pos, current_line
                pos += 1
                in_class = False
                while pos < n and source[pos] != "\n":
                    if source[pos] == "\\":
                        pos += 2
                        continue
                    if source[pos] == "[":
                        in_class = True
                    elif source[pos] == "]":
                        in_class = False
                    elif source[pos] == "/" and not in_class:
                        pos += 1
                        while pos < n and source[pos].isalpha():
                            pos += 1
                        break
                    pos += 1
                emit("regex", source[begin:pos], at)
            else:
                match = _IDENT.match(source, pos)
                if match:
                    emit("id", match.group(), current_line)
                    pos = match.end()
                elif ch.isdigit():
                    end = pos + 1
                    while end < n and source[end].isdigit():
                        end += 1
                    emit("number", source[pos:end], current_line)
                    pos = end
                else:
                    op = next((op for op in ("+=", "=>", "===", "!==", "==",
                                                   "!=", "&&", "||", "??", "?.")
                               if source.startswith(op, pos)), ch)
                    emit("op", op, current_line)
                    if ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                    pos += len(op)
        return pos, current_line

    scan(i, line)
    return tokens


@dataclass
class Value:
    origin: bool = False
    question: bool = False
    literal: str = None
    name: str = None
    member: str = None
    receiver: object = None
    object_kind: str = None
    query_guard: bool = False
    safe_separator: bool = False


class _Analyzer:
    def __init__(self, source, line):
        self.tokens = _tokens(source, line)
        self.pos = 0
        self.env = {}
        self.findings = []
        self.seen = set()

    def report(self, line, message):
        item = (line, message)
        if item not in self.seen:
            self.seen.add(item)
            self.findings.append(item)

    def add(self, left, right, line):
        if left.origin and right.question and not right.safe_separator:
            self.report(line, "query appended to an existing URL or search")
        literal = (left.literal + right.literal
                   if left.literal is not None and right.literal is not None else None)
        if literal is not None and _DOUBLE_VIEW.search(_decode(literal)):
            self.report(line, "literal contains repeated view query")
        return Value(left.origin or right.origin, left.question or right.question,
                     literal=literal)

    def peek(self, value=None):
        if self.pos >= len(self.tokens):
            return False if value is not None else None
        token = self.tokens[self.pos]
        return token.value == value if value is not None else token

    def take(self):
        token = self.peek()
        if token:
            self.pos += 1
        return token

    def expression(self, minimum=0):
        token = self.take()
        if token is None:
            return Value()
        if token.kind in ("str", "number"):
            value = Value(question="?" in _decode(token.value), literal=token.value)
            if _DOUBLE_VIEW.search(_decode(token.value)):
                self.report(token.line, "literal contains repeated view query")
        elif token.kind == "id":
            saved = self.env.get(token.value, Value(
                object_kind=token.value if token.value in
                ("location", "document", "window", "globalThis", "self") else None))
            value = Value(saved.origin, saved.question, saved.literal, token.value,
                          saved.member, saved.receiver, saved.object_kind,
                          saved.query_guard, saved.safe_separator)
        elif token.value == "(":
            value = self.expression()
            if self.peek(")"):
                self.take()
        else:
            return Value()

        while self.peek():
            op = self.peek()
            if op.value in (".", "?.") and minimum <= 20:
                self.take()
                prop = self.take()
                if not prop:
                    break
                value = self.member(value, prop.value)
            elif op.value == "[" and minimum <= 20:
                self.take()
                prop = self.expression()
                if self.peek("]"):
                    self.take()
                value = self.member(value, prop.literal) if prop.literal is not None else Value()
            elif op.value == "(" and minimum <= 20:
                self.take()
                args = []
                while self.peek() and not self.peek(")"):
                    before = self.pos
                    args.append(self.expression(2))
                    if self.peek(","):
                        self.take()
                    elif self.pos == before or not self.peek(")"):
                        break
                if self.peek(")"):
                    self.take()
                value = self.call(value, args, op.line)
            elif op.value in ("+", "+=", "=") and minimum <= (2 if op.value != "+" else 10):
                self.take()
                right = self.expression(11 if op.value == "+" else 2)
                if op.value == "+":
                    value = self.add(value, right, op.line)
                elif op.value == "+=":
                    combined = self.add(value, right, op.line)
                    if value.name:
                        self.env[value.name] = combined
                    value = combined
                else:
                    if value.name:
                        self.env[value.name] = right
                    value = right
            elif op.value == "?" and minimum <= 3:
                self.take()
                yes = self.expression(4)
                if self.peek(":"):
                    self.take()
                    no = self.expression(3)
                    guarded = (value.query_guard and yes.literal is not None
                               and no.literal is not None
                               and yes.literal.startswith("&")
                               and "?" not in yes.literal
                               and no.literal.startswith("?")
                               and no.literal.count("?") == 1)
                    value = Value(yes.origin or no.origin, yes.question or no.question,
                                  safe_separator=guarded)
                else:
                    value = yes
            else:
                break
        return value

    def member(self, base, prop):
        if base.object_kind in ("window", "globalThis", "self") and prop in ("location", "document"):
            return Value(object_kind=prop)
        if base.object_kind == "location" and prop in ("href", "search"):
            return Value(origin=True)
        if base.object_kind == "document" and prop == "URL":
            return Value(origin=True)
        if base.member == "query_split":
            return Value() if prop == "0" else base.receiver
        return Value(member=prop, receiver=base)

    def call(self, callee, args, line):
        if callee.member == "concat" and callee.receiver is not None:
            value = callee.receiver
            for arg in args:
                value = self.add(value, arg, line)
            return value
        if (callee.member == "includes" and callee.receiver and callee.receiver.origin
                and args and args[0].literal == "?"):
            return Value(query_guard=True)
        if callee.member == "split" and callee.receiver and args:
            if args[0].literal == "?":
                # Only indexing [0] actually removes the query.
                return Value(member="query_split", receiver=callee.receiver)
        if callee.name in ("encodeURI", "encodeURIComponent", "decodeURI",
                           "decodeURIComponent", "String") and args:
            return args[0]
        if callee.member in ("toString", "trim", "trimStart", "trimEnd") and callee.receiver:
            return callee.receiver
        return Value()

    def run(self):
        while self.peek():
            before = self.pos
            self.expression()
            if self.pos == before:
                self.take()
        return self.findings


class _Scripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.literals = []
        self.in_script = False
        self.is_js = False

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self.in_script = True
            attrs = dict(attrs)
            script_type = (attrs.get("type") or "").strip().lower().split(";")[0]
            self.is_js = script_type in _JS_TYPES and "src" not in attrs
        else:
            for name, value in attrs:
                if value and _DOUBLE_VIEW.search(_decode(value)):
                    self.literals.append((self.getpos()[0], "literal contains repeated view query"))
                if value and name.startswith("on"):
                    self.scripts.append((value, self.getpos()[0]))
                elif value and value.lstrip().lower().startswith("javascript:"):
                    self.scripts.append((value.lstrip()[len("javascript:"):], self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag.lower() == "script":
            self.in_script = False
            self.is_js = False

    def handle_data(self, data):
        if self.in_script and self.is_js:
            self.scripts.append((data, self.getpos()[0]))
        elif not self.in_script and _DOUBLE_VIEW.search(_decode(data)):
            self.literals.append((self.getpos()[0], "literal contains repeated view query"))


def find_doubled_queries(source):
    """Return descriptions of suspicious builders and repeated-view literals."""
    if re.search(r"<(?:!doctype\s+html|html\b|script\b|a(?:\s|>)|body\b|div\b)", source, re.I):
        parser = _Scripts()
        parser.feed(source)
        findings = list(parser.literals)
        for script, line in parser.scripts:
            findings.extend(_Analyzer(script, line).run())
    else:
        findings = _Analyzer(source, 1).run()
    return [f"line {line}: {message}" for line, message in sorted(set(findings))]
