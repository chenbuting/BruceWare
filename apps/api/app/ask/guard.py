"""检查问数写出来的 SQL。只放行对当前这一张表的查询。"""

from __future__ import annotations

import re

# 这些裸词出现就说明不是纯查询。引号里的同名文字不算。
_FORBIDDEN_WORDS = {
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "attach",
    "detach",
    "pragma",
    "truncate",
    "grant",
    "revoke",
    "vacuum",
    "reindex",
    "into",
    "exec",
    "execute",
    "call",
    "outfile",
    "dumpfile",
    "begin",
    "commit",
    "rollback",
    "lock",
    "unlock",
    "merge",
    "rename",
    "handler",
    "prepare",
    "deallocate",
    "copy",
    "analyze",
    "comment",
    "use",
    "show",
    "describe",
    "explain",
    "upsert",
}

# 这些函数即使包在查询里也可能读文件或装扩展。
_FORBIDDEN_FUNCS = {"load_extension", "writefile", "readfile", "load_file", "fts3_tokenizer"}

# 读完表名后，这些词表示子句开始，不能当成别名跳过。
_STOP_WORDS = {
    "where",
    "group",
    "order",
    "limit",
    "having",
    "union",
    "except",
    "intersect",
    "window",
    "offset",
    "fetch",
    "for",
    "join",
    "left",
    "right",
    "inner",
    "outer",
    "cross",
    "full",
    "on",
    "using",
    "natural",
    "lateral",
    "set",
    "and",
    "or",
}


class _Tok:
    """一个 SQL 片段：word 是没加引号的词，ident 是加了引号的名字，symbol 是符号。"""

    def __init__(self, kind: str, value: str):
        self.kind = kind
        self.value = value


def extract_sql(text: str) -> str:
    """从 AI 的回复里取出查询。只要 SELECT 或 WITH 开头的那一段。"""

    raw = (text or "").strip()
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", raw, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        raw = fenced.group(1).strip()
    found = re.search(r"(?is)\b(with|select)\b", raw)
    if not found:
        raise ValueError("没有写出查询语句。请换个说法。")
    sql = raw[found.start() :].strip()
    if sql.endswith(";"):
        sql = sql[:-1].strip()
    return sql


def check_select(sql: str, allowed) -> str:
    """确认这是一句查询，并且只查允许的那些自己的表。"""

    text = (sql or "").strip()
    if text.endswith(";"):
        text = text[:-1].strip()
    tokens = _tokenize(text)
    if not tokens:
        raise ValueError("没有读到查询语句。")
    first = tokens[0]
    if first.kind != "word" or first.value.lower() not in {"select", "with"}:
        raise ValueError("只允许查询，不能改数据。")
    tables = _scan(tokens)
    if not tables:
        raise ValueError("没有写出要查的表。")
    if isinstance(allowed, str):
        names = {allowed.casefold()}
    else:
        names = {str(name).casefold() for name in allowed}
    for name in tables:
        if name.casefold() not in names:
            raise ValueError("只能查你自己新建的表。")
    return text


def _scan(tokens: list[_Tok]) -> list[str]:
    """扫完全句，记下 FROM / JOIN 后面的表名，并拦住危险词。"""

    found: list[str] = []
    index = 0
    total = len(tokens)
    while index < total:
        token = tokens[index]
        if token.kind == "symbol" and token.value == ";":
            raise ValueError("一次只能查一句。")
        if token.kind == "word" and token.value.lower() in _FORBIDDEN_WORDS:
            raise ValueError("只允许查询，不能改数据。")
        if token.kind in {"word", "ident"} and token.value.lower() in _FORBIDDEN_FUNCS:
            nxt = tokens[index + 1] if index + 1 < total else None
            if nxt is not None and nxt.kind == "symbol" and nxt.value == "(":
                raise ValueError("只允许查询，不能改数据。")
        if token.kind == "word" and token.value.lower() in {"from", "join"}:
            index += 1
            index = _read_tables(tokens, index, found)
            continue
        index += 1
    return found


def _read_tables(tokens: list[_Tok], index: int, found: list[str]) -> int:
    """从 FROM 或 JOIN 后面读表名。括号开头的是子查询，交给外层继续扫。"""

    total = len(tokens)
    while index < total:
        token = tokens[index]
        if token.kind == "symbol" and token.value == "(":
            return index
        if token.kind not in {"word", "ident"}:
            raise ValueError("没有写出要查的表。")
        name = token.value
        index += 1
        if index < total and tokens[index].kind == "symbol" and tokens[index].value == ".":
            raise ValueError("不能带上库名。")
        found.append(name)
        if index < total and tokens[index].kind == "word" and tokens[index].value.lower() == "as":
            index += 1
            if index < total and tokens[index].kind in {"word", "ident"}:
                index += 1
        elif index < total and tokens[index].kind in {"word", "ident"} and tokens[index].value.lower() not in _STOP_WORDS:
            index += 1
        if index < total and tokens[index].kind == "symbol" and tokens[index].value == ",":
            index += 1
            continue
        return index
    return index


def _tokenize(text: str) -> list[_Tok]:
    """把 SQL 拆开。字符串和注释只跳过，不当成表名或关键词。"""

    tokens: list[_Tok] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if text.startswith("--", index):
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("SQL 注释没有结束")
            index = end + 2
            continue
        if char == "'":
            index = _skip_string(text, index)
            continue
        quote = {"`": "`", '"': '"', "[": "]"}.get(char)
        if quote:
            name, index = _read_quoted(text, index + 1, quote)
            tokens.append(_Tok("ident", name))
            continue
        if char.isdigit():
            index += 1
            while index < length and (text[index].isdigit() or text[index] == "."):
                index += 1
            continue
        if char == "_" or char.isalnum():
            start = index
            index += 1
            while index < length and (text[index] == "_" or text[index].isalnum()):
                index += 1
            tokens.append(_Tok("word", text[start:index]))
            continue
        tokens.append(_Tok("symbol", char))
        index += 1
    return tokens


def _skip_string(text: str, index: int) -> int:
    """跳过单引号字符串，里面的分号不当成下一句。"""

    index += 1
    length = len(text)
    while index < length:
        if text[index] == "\\" and index + 1 < length:
            index += 2
            continue
        if text[index] == "'":
            if index + 1 < length and text[index + 1] == "'":
                index += 2
                continue
            return index + 1
        index += 1
    raise ValueError("字符串没有结束")


def _read_quoted(text: str, index: int, quote: str) -> tuple[str, int]:
    """读出引号里的表名或字段名。"""

    chars: list[str] = []
    length = len(text)
    while index < length:
        if text[index] == quote:
            if quote != "]" and index + 1 < length and text[index + 1] == quote:
                chars.append(quote)
                index += 2
                continue
            return "".join(chars), index + 1
        chars.append(text[index])
        index += 1
    raise ValueError("名字的引号没有闭合")
