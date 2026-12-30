"""Finds SQL that SQLite accepts and PostgreSQL rejects. It says nothing when it is not sure."""

from __future__ import annotations

import re

TOKEN = re.compile(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|\"[^\"]*\"|\w+|\S", re.S)
WORD = re.compile(r"[a-z_]\w*")
AGGREGATES = {"count", "sum", "total", "avg", "min", "max", "group_concat", "string_agg", "json_group_array", "json_group_object"}
KEYWORDS = {"all", "and", "as", "asc", "between", "case", "collate", "current_date", "current_time", "current_timestamp", "desc", "distinct",
            "else", "end", "escape", "exists", "false", "glob", "in", "is", "isnull", "like", "nocase", "not", "notnull", "null", "or", "then", "true", "when"}
CLAUSES = {"from", "where", "group", "having", "window", "order", "limit"}
SET = {"union", "intersect", "except", ";"}


def notes(sql: str, setup: str) -> str:
    """One or two sentences for the user, or nothing."""
    tokens = _tokens(sql)
    queries = _queries(tokens)
    given = set(_tokens(setup))
    aliases = [alias for q in queries for _, alias in map(_alias, _split(q["select"])) if alias]
    found = []
    for query in queries:
        if bare := _bare(query, tokens, setup):
            found.append(f"{_list(bare)} {'is' if len(bare) == 1 else 'are'} neither in GROUP BY nor inside a function such as MAX or SUM. "
                         "SQLite then takes the value from any row.")
        own = [alias for _, alias in map(_alias, _split(query["select"])) if alias]
        for clause in ("where", "having"):
            used = [a for a in own if a in _outer(query[clause]) and a not in given and aliases.count(a) == 1]
            if used:
                found.append(f"{_list(used)} is a name from SELECT, which can't be used in {clause.upper()}.")
    return f"PostgreSQL would reject this query: {' '.join(dict.fromkeys(found))}" if found else ""


def _tokens(sql: str) -> list[str]:
    """Lower case, without comments and without the table in `table.column`."""
    tokens = [t.strip('"').lower() if t[0] != "'" else t for t in TOKEN.findall(sql) if not t.startswith(("--", "/*"))]
    return [t for n, t in enumerate(tokens) if t != "." and tokens[n + 1:n + 2] != ["."]]


def _close(tokens: list[str], start: int) -> int:
    """The place after the bracket that closes the one at `start`."""
    depth = 0
    for n in range(start, len(tokens)):
        depth += (tokens[n] == "(") - (tokens[n] == ")")
        if not depth:
            return n + 1
    return len(tokens)


def _queries(tokens: list[str]) -> list[dict[str, list[str]]]:
    """Every SELECT, also those in brackets, as its clauses."""
    result = []
    for start, token in enumerate(tokens):
        if token != "select":
            continue
        query: dict[str, list[str]] = {name: [] for name in ("select", *CLAUSES)}
        clause, n = "select", start + 1
        while n < len(tokens) and tokens[n] != ")" and tokens[n] not in SET:
            if tokens[n] in CLAUSES:
                clause, n = tokens[n], n + 1
                continue
            end = _close(tokens, n) if tokens[n] == "(" else n + 1
            query[clause] += tokens[n:end]
            n = end
        query["group"] = query["group"][1:]  # without "by"
        result.append(query)
    return result


def _split(tokens: list[str]) -> list[list[str]]:
    parts: list[list[str]] = [[]]
    n = 0
    while n < len(tokens):
        end = _close(tokens, n) if tokens[n] == "(" else n + 1
        if tokens[n] == ",":
            parts.append([])
        else:
            parts[-1] += tokens[n:end]
        n = end
    return [p for p in parts if p]


def _alias(item: list[str]) -> tuple[list[str], str]:
    """The expression and its new name."""
    while item[:1] in (["distinct"], ["all"]):
        item = item[1:]
    if len(item) > 1 and WORD.fullmatch(item[-1]) and item[-1] not in KEYWORDS:
        if item[-2] == "as":
            return item[:-2], item[-1]
        if item[-2] in (")", "end") or (re.fullmatch(r"\w+|'.*'", item[-2], re.S) and item[-2] not in KEYWORDS):
            return item[:-1], item[-1]
    return item, ""


def _outer(tokens: list[str]) -> list[str]:
    """Without subqueries."""
    result, n = [], 0
    while n < len(tokens):
        if tokens[n] == "(" and tokens[n + 1:n + 2] in (["select"], ["with"]):
            n = _close(tokens, n)
        else:
            result.append(tokens[n])
            n += 1
    return result


def _bare(query: dict[str, list[str]], tokens: list[str], setup: str) -> list[str]:
    items = [_alias(i) for i in _split(query["select"])]
    groups = []
    for group in _split(query["group"]):
        number = int(group[0]) if len(group) == 1 and group[0].isdecimal() else 0
        named = next((e for e, alias in items if group == [alias]), group)
        groups.append(items[number - 1][0] if 0 < number <= len(items) else named)
        groups.append(group)
    if any(g[0] in ("rollup", "cube", "grouping") for g in groups if g) or _has_key(groups, tokens, setup):
        return []
    left = [_without(_outer(e), groups) for e, _ in items]
    if not groups and not any(aggregate for _, aggregate in left):
        return []
    return list(dict.fromkeys(name for names, _ in left for name in names))


def _without(tokens: list[str], groups: list[list[str]]) -> tuple[list[str], bool]:
    """Columns that are neither grouped nor aggregated, and whether there is an aggregate."""
    if tokens == ["*"]:
        return (["*"] if ["*"] not in groups else []), False
    names, aggregate, n = [], False, 0
    while n < len(tokens):
        token, call = tokens[n], tokens[n + 1:n + 2] == ["("]
        if group := next((g for g in groups if g and tokens[n:n + len(g)] == g), None):
            n += len(group)
        elif call and WORD.fullmatch(token) and token not in KEYWORDS:
            end = _close(tokens, n + 1)
            single = len(_split(tokens[n + 2:end - 1])) < 2 or token not in ("min", "max")  # MAX(a, b) compares two values
            after = end
            if tokens[after:after + 1] == ["filter"]:
                after = _close(tokens, after + 1)
            if tokens[after:after + 1] == ["over"]:  # a window function: not judged
                n = _close(tokens, after + 1) if tokens[after + 1:after + 2] == ["("] else after + 2
            elif token in AGGREGATES and single:
                aggregate, n = True, after
            else:
                n += 1
        elif token == "as":  # the type in CAST(x AS INT)
            n += 2
        else:
            if WORD.fullmatch(token) and token not in KEYWORDS:
                names.append(token)
            n += 1
    return names, aggregate


def _has_key(groups: list[list[str]], tokens: list[str], setup: str) -> bool:
    """Grouping by the primary key of a table allows its other columns, also in PostgreSQL."""
    for table, body in re.findall(r"create\s+table\s+(?:if\s+not\s+exists\s+)?\"?(\w+)\"?\s*\((.*?)(?:;|\Z)", setup.lower(), re.S):
        keys = re.findall(r"(\w+)[^,()]*(?:\([^)]*\)[^,()]*)?primary\s+key(?!\s*\()", body)
        keys += [k.strip() for found in re.findall(r"primary\s+key\s*\(([^)]*)\)", body) for k in found.split(",")]
        if table in tokens and any([key] in groups for key in keys):
            return True
    return False


def _list(names: list[str]) -> str:
    names = ["every column (*)" if n == "*" else n for n in names]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
