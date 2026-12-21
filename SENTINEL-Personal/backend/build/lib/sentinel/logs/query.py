"""Hand-written tokenizer, AST parser, ClickHouse SQL compiler, and DemoLogStore evaluator for SENTINEL Query Language (Step 5 / C1)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import re
from typing import Any

from sentinel.stores.logs import LogLine

_FIELD_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_BUILTIN_FIELDS = {
    "app": "ResourceAttributes['sentinel.app']",
    "component": "ResourceAttributes['sentinel.component']",
    "host": "ResourceAttributes['host.name']",
    "level": "SeverityText",
    "message": "Body",
    "trace_id": "TraceId",
}


class QueryParseError(ValueError):
    def __init__(self, pos: int, message: str) -> None:
        super().__init__(message)
        self.pos = pos
        self.message = message


@dataclass(frozen=True)
class Token:
    kind: str  # WORD, PHRASE, COLON, PIPE, LPAREN, RPAREN, COMMA, MINUS, OP
    value: str
    pos: int


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "|":
            tokens.append(Token("PIPE", "|", i))
            i += 1
        elif ch == "(":
            tokens.append(Token("LPAREN", "(", i))
            i += 1
        elif ch == ")":
            tokens.append(Token("RPAREN", ")", i))
            i += 1
        elif ch == ",":
            tokens.append(Token("COMMA", ",", i))
            i += 1
        elif ch == ":":
            tokens.append(Token("COLON", ":", i))
            i += 1
        elif ch == "-" and (i + 1 < n and not text[i + 1].isspace()):
            tokens.append(Token("MINUS", "-", i))
            i += 1
        elif ch == '"':
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if text[i] == '"':
                    closed = True
                    i += 1
                    break
                buf.append(text[i])
                i += 1
            if not closed:
                raise QueryParseError(start, "Unterminated quoted string")
            tokens.append(Token("PHRASE", "".join(buf), start))
        elif text[i : i + 2] in (">=", "<="):
            tokens.append(Token("OP", text[i : i + 2], i))
            i += 2
        elif ch in (">", "<"):
            tokens.append(Token("OP", ch, i))
            i += 1
        else:
            start = i
            while i < n and not text[i].isspace() and text[i] not in '|:(),"':
                i += 1
            tokens.append(Token("WORD", text[start:i], start))
        continue
    return tokens


# --- AST ---
@dataclass(frozen=True)
class TermNode:
    negated: bool
    field: str | None  # None = full-text search
    op: str            # ":", "=", "like", ">", ">=", "<", "<="
    value: str


@dataclass(frozen=True)
class BoolNode:
    op: str  # "AND" | "OR"
    children: tuple[Any, ...]


@dataclass(frozen=True)
class AggSpec:
    fn: str  # count, avg, p95, max, min, sum
    key: str | None


@dataclass(frozen=True)
class StatsCmd:
    aggs: list[AggSpec]
    by: list[str]


@dataclass(frozen=True)
class TopRareCmd:
    kind: str  # "top" | "rare"
    n: int
    key: str


@dataclass(frozen=True)
class SortCmd:
    key: str
    desc: bool


@dataclass(frozen=True)
class FieldsCmd:
    keys: list[str]


@dataclass(frozen=True)
class HeadCmd:
    n: int


@dataclass(frozen=True)
class QueryAST:
    filter_node: Any | None
    commands: list[Any] = field(default_factory=list)


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.idx = 0

    def peek(self, offset: int = 0) -> Token | None:
        p = self.idx + offset
        return self.tokens[p] if p < len(self.tokens) else None

    def pop(self) -> Token:
        t = self.tokens[self.idx]
        self.idx += 1
        return t

    def parse(self) -> QueryAST:
        filt = None
        if self.peek() is not None and self.peek().kind != "PIPE":
            filt = self.parse_or()
        cmds: list[Any] = []
        while self.peek() is not None:
            t = self.pop()
            if t.kind != "PIPE":
                raise QueryParseError(t.pos, f"Expected '|' before '{t.value}'")
            cmds.append(self.parse_command())
        return QueryAST(filter_node=filt, commands=cmds)

    def parse_or(self) -> Any:
        left = self.parse_and()
        children = [left]
        while self.peek() is not None and self.peek().kind == "WORD" and self.peek().value.upper() == "OR":
            self.pop()
            children.append(self.parse_and())
        return children[0] if len(children) == 1 else BoolNode("OR", tuple(children))

    def parse_and(self) -> Any:
        children = [self.parse_term()]
        while self.peek() is not None:
            nxt = self.peek()
            if nxt.kind in ("PIPE", "RPAREN"):
                break
            if nxt.kind == "WORD" and nxt.value.upper() == "OR":
                break
            if nxt.kind == "WORD" and nxt.value.upper() == "AND":
                self.pop()
            children.append(self.parse_term())
        return children[0] if len(children) == 1 else BoolNode("AND", tuple(children))

    def parse_term(self) -> Any:
        neg = False
        if self.peek() is not None and self.peek().kind == "MINUS":
            self.pop()
            neg = True
        t = self.peek()
        if t is None:
            raise QueryParseError(0, "Unexpected end of query")
        if t.kind == "LPAREN":
            self.pop()
            inner = self.parse_or()
            close = self.peek()
            if close is None or close.kind != "RPAREN":
                raise QueryParseError(t.pos, "Unclosed '('")
            self.pop()
            if neg:
                return BoolNode("NOT", (inner,))
            return inner
        if t.kind == "PHRASE":
            self.pop()
            return TermNode(negated=neg, field=None, op="phrase", value=t.value)
        if t.kind == "WORD":
            self.pop()
            if self.peek() is not None and self.peek().kind == "COLON":
                self.pop()
                op = ":"
                if self.peek() is not None and self.peek().kind == "OP":
                    op = self.pop().value
                val_tok = self.peek()
                if val_tok is None or val_tok.kind not in ("WORD", "PHRASE"):
                    raise QueryParseError(t.pos, f"Expected value after '{t.value}:'")
                self.pop()
                return TermNode(negated=neg, field=t.value, op=op, value=val_tok.value)
            return TermNode(negated=neg, field=None, op="word", value=t.value)
        raise QueryParseError(t.pos, f"Unexpected token '{t.value}'")

    def parse_command(self) -> Any:
        t = self.peek()
        if t is None or t.kind != "WORD":
            raise QueryParseError(t.pos if t else 0, "Expected command after '|'")
        cmd = self.pop().value.lower()
        if cmd == "head":
            n_tok = self.peek()
            n = int(self.pop().value) if (n_tok and n_tok.kind == "WORD" and n_tok.value.isdigit()) else 10
            return HeadCmd(n=max(1, min(10000, n)))
        if cmd in ("top", "rare"):
            n_tok = self.peek()
            if n_tok and n_tok.kind == "WORD" and n_tok.value.isdigit():
                n = int(self.pop().value)
            else:
                n = 10
            k_tok = self.peek()
            if k_tok is None or k_tok.kind != "WORD":
                raise QueryParseError(t.pos, f"Expected field after '{cmd}'")
            return TopRareCmd(kind=cmd, n=max(1, min(100, n)), key=self.pop().value)
        if cmd == "sort":
            desc = False
            if self.peek() is not None and self.peek().kind == "MINUS":
                self.pop()
                desc = True
            k_tok = self.peek()
            if k_tok is None or k_tok.kind != "WORD":
                raise QueryParseError(t.pos, "Expected field after 'sort'")
            key = self.pop().value
            if key.startswith("-"):
                desc = True
                key = key[1:]
            return SortCmd(key=key, desc=desc)
        if cmd == "fields":
            keys: list[str] = []
            while self.peek() is not None and self.peek().kind != "PIPE":
                if self.peek().kind == "COMMA":
                    self.pop()
                    continue
                keys.append(self.pop().value)
            return FieldsCmd(keys=keys)
        if cmd == "stats":
            aggs: list[AggSpec] = []
            while self.peek() is not None and self.peek().kind != "PIPE":
                if self.peek().kind == "WORD" and self.peek().value.lower() == "by":
                    break
                if self.peek().kind == "COMMA":
                    self.pop()
                    continue
                fn_tok = self.pop()
                if fn_tok.kind != "WORD":
                    raise QueryParseError(fn_tok.pos, f"Expected aggregation function, got '{fn_tok.value}'")
                fn = fn_tok.value.lower()
                arg: str | None = None
                if self.peek() is not None and self.peek().kind == "LPAREN":
                    self.pop()
                    if self.peek() is not None and self.peek().kind == "WORD":
                        arg = self.pop().value
                    if self.peek() is None or self.peek().kind != "RPAREN":
                        raise QueryParseError(fn_tok.pos, f"Expected ')' after '{fn}('")
                    self.pop()
                if fn not in ("count", "avg", "p95", "max", "min", "sum"):
                    raise QueryParseError(fn_tok.pos, f"Unsupported stats aggregation '{fn}'")
                aggs.append(AggSpec(fn, arg))
            by_keys: list[str] = []
            if self.peek() is not None and self.peek().kind == "WORD" and self.peek().value.lower() == "by":
                self.pop()
                while self.peek() is not None and self.peek().kind != "PIPE":
                    if self.peek().kind == "COMMA":
                        self.pop()
                        continue
                    ktok = self.pop()
                    kval = ktok.value
                    if self.peek() is not None and self.peek().kind == "LPAREN":
                        self.pop()
                        inner = self.pop().value if (self.peek() is not None and self.peek().kind == "WORD") else ""
                        if self.peek() is None or self.peek().kind != "RPAREN":
                            raise QueryParseError(ktok.pos, f"Expected ')' after '{kval}('")
                        self.pop()
                        kval = f"{kval}({inner})"
                    by_keys.append(kval)
            return StatsCmd(aggs=aggs or [AggSpec("count", None)], by=by_keys)
        raise QueryParseError(t.pos, f"Unknown command '{cmd}'")


def parse_query(text: str) -> QueryAST:
    tokens = tokenize(text)
    if not tokens:
        return QueryAST(filter_node=None, commands=[])
    return _Parser(tokens).parse()


def _field_sql_expr(name: str, params: dict[str, Any], field_defs: dict[str, Any] | None = None) -> str:
    if name in _BUILTIN_FIELDS:
        return _BUILTIN_FIELDS[name]
    attr_name = name[6:] if name.startswith("field.") else name
    if not _FIELD_NAME_RE.match(attr_name):
        raise QueryParseError(0, f"Invalid field name '{name}'")
    if field_defs and attr_name in field_defs:
        fd = field_defs[attr_name]
        if getattr(fd, "kind", "") == "json":
            k = f"jk_{len(params)}"
            params[k] = attr_name
            return f"coalesce(nullIf(LogAttributes[{{{k}:String}}], ''), JSONExtractString(Body, {{{k}:String}}))"
    k = f"fk_{len(params)}"
    params[k] = attr_name
    return f"LogAttributes[{{{k}:String}}]"


def _compile_node(node: Any, params: dict[str, Any], field_defs: dict[str, Any] | None = None) -> str:
    if isinstance(node, BoolNode):
        if node.op == "NOT":
            return f"NOT ({_compile_node(node.children[0], params, field_defs)})"
        joiner = f" {node.op} "
        return "(" + joiner.join(_compile_node(c, params, field_defs) for c in node.children) + ")"
    if isinstance(node, TermNode):
        if node.field is None:
            p = f"p_{len(params)}"
            params[p] = node.value
            expr = f"positionCaseInsensitive(Body, {{{p}:String}}) > 0"
        else:
            col = _field_sql_expr(node.field, params, field_defs)
            p = f"p_{len(params)}"
            if node.op in (">", ">=", "<", "<="):
                try:
                    params[p] = float(node.value)
                except ValueError as exc:
                    raise QueryParseError(0, f"Numeric value expected for '{node.op}'") from exc
                expr = f"toFloat64OrZero({col}) {node.op} {{{p}:Float64}}"
            elif "*" in node.value:
                escaped = node.value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").replace("*", "%")
                params[p] = escaped
                expr = f"{col} LIKE {{{p}:String}}"
            else:
                params[p] = node.value
                expr = f"{col} = {{{p}:String}}"
        return f"NOT ({expr})" if node.negated else expr
    raise QueryParseError(0, "Unsupported AST node")


def compile_clickhouse(
    ast: QueryAST,
    scope_where: str,
    scope_params: dict[str, Any],
    field_defs: dict[str, Any] | None = None,
    database: str = "sentinel",
) -> tuple[str, dict[str, Any], str]:
    """Compile AST to parameterized ClickHouse SQL. Returns (sql, params, result_kind)."""
    params = dict(scope_params)
    where = scope_where
    if ast.filter_node is not None:
        where = f"({scope_where}) AND ({_compile_node(ast.filter_node, params, field_defs)})"

    limit = 200
    for cmd in ast.commands:
        if isinstance(cmd, HeadCmd):
            limit = min(10000, cmd.n)
        elif isinstance(cmd, TopRareCmd):
            col = _field_sql_expr(cmd.key, params, field_defs)
            order = "DESC" if cmd.kind == "top" else "ASC"
            sql = (
                f"SELECT {col} AS value, count() AS count FROM {database}.otel_logs "
                f"WHERE {where} AND {col} != '' GROUP BY value ORDER BY count {order} LIMIT {int(cmd.n)} "
                f"SETTINGS max_execution_time=30, max_result_rows=10000, readonly=1"
            )
            return sql, params, "table"
        elif isinstance(cmd, StatsCmd):
            select_parts: list[str] = []
            group_parts: list[str] = []
            kind = "table"
            for bk in cmd.by:
                m = re.match(r"^bin\((\d+)(s|m|h)\)$", bk)
                if m:
                    mult = {"s": 1, "m": 60, "h": 3600}[m.group(2)]
                    sec = max(1, int(m.group(1)) * mult)
                    select_parts.append(f"toStartOfInterval(Timestamp, INTERVAL {sec} SECOND) AS bucket")
                    group_parts.append("bucket")
                    kind = "series"
                else:
                    col = _field_sql_expr(bk, params, field_defs)
                    select_parts.append(f"{col} AS {bk.replace('.', '_')}")
                    group_parts.append(bk.replace(".", "_"))
            for agg in cmd.aggs:
                if agg.fn == "count":
                    select_parts.append("count() AS count")
                elif agg.fn in ("avg", "min", "max", "sum") and agg.key:
                    col = _field_sql_expr(agg.key, params, field_defs)
                    select_parts.append(f"{agg.fn}(toFloat64OrZero({col})) AS {agg.fn}_{agg.key.replace('.', '_')}")
                elif agg.fn == "p95" and agg.key:
                    col = _field_sql_expr(agg.key, params, field_defs)
                    select_parts.append(f"quantile(0.95)(toFloat64OrZero({col})) AS p95_{agg.key.replace('.', '_')}")
            gb = f"GROUP BY {', '.join(group_parts)}" if group_parts else ""
            ob = "ORDER BY bucket ASC" if "bucket" in group_parts else ""
            sql = (
                f"SELECT {', '.join(select_parts)} FROM {database}.otel_logs WHERE {where} {gb} {ob} LIMIT 1000 "
                f"SETTINGS max_execution_time=30, max_result_rows=10000, readonly=1"
            )
            return sql, params, kind

    sql = (
        f"SELECT Timestamp, SeverityText, Body, ResourceAttributes, LogAttributes "
        f"FROM {database}.otel_logs WHERE {where} ORDER BY Timestamp DESC LIMIT {int(limit)} "
        f"SETTINGS max_execution_time=30, max_result_rows=10000, readonly=1"
    )
    return sql, params, "lines"


def _eval_line(node: Any, ln: LogLine) -> bool:
    if isinstance(node, BoolNode):
        if node.op == "NOT":
            return not _eval_line(node.children[0], ln)
        if node.op == "OR":
            return any(_eval_line(c, ln) for c in node.children)
        return all(_eval_line(c, ln) for c in node.children)
    if isinstance(node, TermNode):
        if node.field is None:
            ok = node.value.lower() in ln.message.lower()
        else:
            fval = _extract_line_field(ln, node.field)
            if node.op in (">", ">=", "<", "<="):
                try:
                    num = float(fval)
                    thr = float(node.value)
                    ok = (num > thr) if node.op == ">" else (num >= thr) if node.op == ">=" else (num < thr) if node.op == "<" else (num <= thr)
                except ValueError:
                    ok = False
            elif "*" in node.value:
                rx = re.compile("^" + re.escape(node.value).replace(r"\*", ".*") + "$", re.IGNORECASE)
                ok = bool(rx.match(fval))
            else:
                ok = fval.lower() == node.value.lower()
        return (not ok) if node.negated else ok
    return True


def _extract_line_field(ln: LogLine, field_name: str) -> str:
    if field_name == "app":
        return ln.app
    if field_name == "component":
        return ln.component
    if field_name == "host":
        return ln.host
    if field_name == "level":
        return ln.level
    if field_name == "message":
        return ln.message
    if field_name == "trace_id":
        return str((ln.attributes or {}).get("trace_id", ""))
    key = field_name[6:] if field_name.startswith("field.") else field_name
    return str((ln.attributes or {}).get(key, ""))


def eval_demo(ast: QueryAST, lines: list[LogLine]) -> dict[str, Any]:
    """Execute AST in-memory over DemoLogStore LogLines (stg_demo)."""
    matched = [ln for ln in lines if ast.filter_node is None or _eval_line(ast.filter_node, ln)]
    for cmd in ast.commands:
        if isinstance(cmd, HeadCmd):
            matched = matched[: cmd.n]
        elif isinstance(cmd, TopRareCmd):
            counts = Counter(_extract_line_field(ln, cmd.key) for ln in matched if _extract_line_field(ln, cmd.key))
            items = counts.most_common(cmd.n) if cmd.kind == "top" else sorted(counts.items(), key=lambda x: x[1])[: cmd.n]
            return {"kind": "table", "columns": ["value", "count"], "rows": [{"value": k, "count": v} for k, v in items]}
        elif isinstance(cmd, StatsCmd):
            if any(re.match(r"^bin\(", bk) for bk in cmd.by):
                buckets: Counter[int] = Counter(int(ln.at.timestamp()) // 300 * 300 for ln in matched)
                rows = [
                    {"bucket": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"), "count": cnt}
                    for ts, cnt in sorted(buckets.items())
                ]
                return {"kind": "series", "columns": ["bucket", "count"], "rows": rows}
            return {"kind": "table", "columns": ["count"], "rows": [{"count": len(matched)}]}
    return {
        "kind": "lines",
        "columns": ["at", "app", "component", "host", "level", "message"],
        "rows": [
            {
                "at": ln.at.isoformat().replace("+00:00", "Z"),
                "app": ln.app,
                "component": ln.component,
                "host": ln.host,
                "level": ln.level,
                "message": ln.message,
                "attributes": ln.attributes,
            }
            for ln in matched[:200]
        ],
    }


def extract_fields_from_line(line_text: str, fields_cfg: list[Any]) -> dict[str, str]:
    """Extract configured LogFields from a single raw log line (POST /api/logs/fields/test)."""
    out: dict[str, str] = {}
    parsed_json: dict[str, Any] | None = None
    for fd in fields_cfg:
        if fd.kind == "json":
            if parsed_json is None:
                try:
                    obj = json.loads(line_text)
                    parsed_json = obj if isinstance(obj, dict) else {}
                except Exception:
                    parsed_json = {}
            if fd.name in parsed_json:
                out[fd.name] = str(parsed_json[fd.name])
        elif fd.kind == "kv":
            m = re.search(rf"\b{re.escape(fd.name)}=([^\s,;]+)", line_text)
            if m:
                out[fd.name] = m.group(1).strip('"')
        elif fd.kind == "regex" and fd.pattern:
            m = re.search(fd.pattern, line_text)
            if m:
                out[fd.name] = m.group(1) if m.groups() else m.group(0)
    return out
