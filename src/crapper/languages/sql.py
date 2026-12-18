"""PostgreSQL routines and declarative SQL structural complexity.

No database connection or SQL execution is performed.
"""

from pathlib import PurePosixPath
import warnings

from crapper.model import Function

_PL_DECISIONS = {
    "PLpgSQL_stmt_if", "PLpgSQL_if_elsif", "PLpgSQL_case_when",
    "PLpgSQL_stmt_while", "PLpgSQL_stmt_loop", "PLpgSQL_stmt_fori",
    "PLpgSQL_stmt_fors", "PLpgSQL_stmt_forc", "PLpgSQL_stmt_dynfors",
    "PLpgSQL_stmt_foreach_a", "PLpgSQL_exception",
}


def _nodes(root):
    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                yield key, value
                stack.append(value)
        elif isinstance(node, (tuple, list)):
            stack.extend(node)


def _logic(query):
    from pglast import scan

    return sum(token.name in {"AND", "OR"} for token in scan(query))


def _pl_complexity(statement):
    from pglast import parse_plpgsql

    score = 1
    for kind, value in _nodes(parse_plpgsql(statement)):
        if kind in _PL_DECISIONS:
            score += 1
        elif kind == "PLpgSQL_stmt_exit" and value.get("cond"):
            score += 1
        elif kind == "PLpgSQL_expr":
            score += _logic(value.get("query", ""))
    return score


def _ast_nodes(root):
    from pglast import ast

    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Node):
            yield node
            stack.extend(getattr(node, key) for key in node)
        elif isinstance(node, (tuple, list)):
            stack.extend(node)


def _structural(root):
    from pglast import ast, enums

    score = 1
    for node in _ast_nodes(root):
        if isinstance(node, (ast.JoinExpr, ast.SubLink, ast.RangeSubselect,
                             ast.CommonTableExpr, ast.CaseWhen)):
            score += 1
        elif isinstance(node, ast.BoolExpr) and node.boolop != enums.BoolExprType.NOT_EXPR:
            score += max(0, len(node.args or ()) - 1)
        elif isinstance(node, ast.SelectStmt) and node.op != enums.SetOperation.SETOP_NONE:
            score += 1
    return score


def _routine(stmt, text):
    from pglast import ast, parse_sql

    names = [name.sval for name in stmt.funcname]
    options = {opt.defname: opt.arg for opt in stmt.options or ()}
    language = options.get("language")
    language = language.sval.lower() if isinstance(language, ast.String) else None
    if language == "plpgsql":
        score = _pl_complexity(text)
    elif language == "sql" or stmt.sql_body is not None:
        body = options.get("as")
        score = _structural(parse_sql(body[0].sval)) if body else _structural(stmt.sql_body)
    else:
        return None
    schema = ".".join(names[:-1]) or "public"
    return schema, names[-1], score


def _describe(stmt, text, fallback, number):
    from pglast import ast

    if isinstance(stmt, ast.CreateFunctionStmt):
        return _routine(stmt, text)
    if isinstance(stmt, ast.DoStmt):
        lang = next((o.arg.sval.lower() for o in stmt.args if o.defname == "language"), "plpgsql")
        if lang == "plpgsql":
            return fallback, f"DO#{number}", _pl_complexity(text)
        return None
    if isinstance(stmt, ast.ViewStmt):
        return stmt.view.schemaname or "public", stmt.view.relname, _structural(stmt.query)
    if isinstance(stmt, ast.CreateTableAsStmt) and stmt.objtype.name == "OBJECT_MATVIEW":
        rel = stmt.into.rel
        return rel.schemaname or "public", rel.relname, _structural(stmt.query)
    if isinstance(stmt, (ast.SelectStmt, ast.InsertStmt, ast.UpdateStmt,
                         ast.DeleteStmt, ast.MergeStmt)):
        label = "SELECT" if isinstance(stmt, ast.SelectStmt) else type(stmt).__name__.removesuffix("Stmt").upper()
        return fallback, f"{label}#{number}", _structural(stmt)
    return None


def functions_in_source(source, path, project_root=None):
    from pglast import parse_sql, split
    from pglast.parser import ParseError

    del project_root
    fallback = str(PurePosixPath(path).with_suffix("")).replace("/", ".")
    found = []
    try:
        sections = split(source, with_parser=False, only_slices=True)
    except ParseError as exc:
        warnings.warn(f"{path}: PostgreSQL scanner: {exc}")
        return found
    for number, span in enumerate(sections, 1):
        text = source[span]
        try:
            parsed = parse_sql(text)
            if not parsed:
                continue
            raw = parsed[0]
            info = _describe(raw.stmt, text, fallback, number)
        except ParseError as exc:
            warnings.warn(f"{path}:{source.count(chr(10), 0, span.start) + 1}: {exc}")
            continue
        if info is None:
            continue
        namespace, name, score = info
        start = span.start + raw.stmt_location
        end = span.stop
        found.append(Function(
            name=name, namespace=namespace, complexity=score,
            start_line=source.count("\n", 0, start) + 1,
            end_line=source.count("\n", 0, end) + 1,
            path=path, language="sql",
            start_byte=len(source[:start].encode("utf-8")),
            end_byte=len(source[:end].encode("utf-8")),
        ))
    return found
