"""PHP functions and methods, including Drupal's procedural hooks."""

from functools import lru_cache
from pathlib import PurePosixPath

from crapper.languages.treesitter import complexity, end_line, node_text, start_line
from crapper.model import Function

_TYPES = {"class_declaration", "trait_declaration", "interface_declaration",
          "enum_declaration", "anonymous_class"}
_UNITS = {"function_definition", "method_declaration"}
_DECISIONS = {
    "if_statement", "else_if_clause", "for_statement", "foreach_statement",
    "while_statement", "do_statement", "catch_clause", "conditional_expression",
    "case_statement", "default_statement", "match_conditional_expression",
    "match_default_expression", "nullsafe_member_access_expression",
    "nullsafe_member_call_expression",
}
_OPERATORS = {"&&", "||", "and", "or", "??", "??=", "xor"}


@lru_cache(maxsize=1)
def _parser():
    from tree_sitter import Language, Parser
    import tree_sitter_php

    return Parser(Language(tree_sitter_php.language_php()))


def _decision(node):
    if node.type in _DECISIONS:
        return True
    if node.type in {"binary_expression", "augmented_assignment_expression"}:
        return any(child.type.lower() in _OPERATORS for child in node.children)
    return False


def _name(data, node):
    ident = node.child_by_field_name("name")
    return node_text(data, ident) if ident is not None else ""


def _entry(data, node, namespace, path):
    return Function(
        name=_name(data, node), namespace=namespace,
        complexity=complexity(node.child_by_field_name("body"), _decision,
                              lambda n: n.type in _TYPES or n.type in _UNITS),
        start_line=start_line(node), end_line=end_line(node),
        path=path, language="php", start_byte=node.start_byte, end_byte=node.end_byte,
    )


def functions_in_source(source, path, project_root=None):
    del project_root
    data = source.encode("utf-8")
    tree = _parser().parse(data)
    fallback = str(PurePosixPath(path).with_suffix("")).replace("/", ".")
    found = []

    def walk(children, namespace="", classes=()):
        for node in children:
            if node.type == "namespace_definition":
                name = _name(data, node)
                body = node.child_by_field_name("body")
                if body is None:
                    namespace = name
                else:
                    walk(body.named_children, name)
            elif node.type in _TYPES:
                name = _name(data, node)
                if name:
                    walk(node.named_children, namespace, (*classes, name))
            elif node.type in _UNITS:
                if node.child_by_field_name("body") is not None:
                    qualified = "\\".join(filter(None, (namespace, *classes))) or fallback
                    found.append(_entry(data, node, qualified, path))
            else:
                walk(node.named_children, namespace, classes)

    walk(tree.root_node.named_children)
    return found
