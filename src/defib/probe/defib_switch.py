"""Fits an off switch to every function of the patient while its source is compiled.

The files on disk stay untouched and line numbers do not move. A switched-off function
returns at once, as if its body had been deleted. Switches work only while a test is
running, so importing the package always behaves normally.
"""
import ast
import builtins
import importlib.machinery
import json
import os

_open, _write = os.open, os.write  # tests may patch the originals
_seen = set()
_fd = None
files, off, everything = frozenset(), frozenset(), False
current = None  # the running test; child processes learn it from the environment


def switch(name):
    """First line of every patient function. True means: return without doing anything."""
    if current is None:
        return False
    if (current, name) not in _seen:
        _seen.add((current, name))
        _write(_fd, (json.dumps([current, name]) + "\n").encode())
    return everything or name in off


class _Fitter(ast.NodeTransformer):
    def __init__(self, file):
        self.path, self.file = [], file

    def visit_ClassDef(self, node):
        self.path.append(node.name)
        self.generic_visit(node)
        self.path.pop()
        return node

    def visit_FunctionDef(self, node):
        name = self.file + "::" + ".".join(self.path + [node.name])
        body = node.body
        first = body[0]
        doc = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
        near = body[1] if doc and len(body) > 1 else first
        call = ast.Call(ast.Name("__defib_switch__", ast.Load()), [ast.Constant(name)], [])
        test = ast.copy_location(ast.If(call, [ast.Return(None)], []), near)
        body.insert(1 if doc else 0, ast.fix_missing_locations(test))
        return node  # functions inside this one go quiet together with it

    visit_AsyncFunctionDef = visit_FunctionDef


def organ(path):
    """The patient's own name for a source file, or None if it is not part of the patient."""
    path = os.path.abspath(path).replace(os.sep, "/")
    if "/site-packages/" in path:
        name = path.rsplit("/site-packages/", 1)[1]
        return name if name in files else None
    parts = path.split("/")
    if {"test", "tests", "testing", "docs", "examples"} & set(parts):
        return None
    return next((n for n in ("/".join(parts[i:]) for i in range(1, len(parts))) if n in files), None)


def install():
    global files, off, everything, current, _fd
    with open(os.environ["DEFIB_PLAN"]) as f:
        plan = json.load(f)
    files, off, everything = frozenset(plan["files"]), frozenset(plan["off"]), plan["everything"]
    current = (os.environ.get("PYTEST_CURRENT_TEST") or "").rsplit(" (", 1)[0] or None
    _fd = _open("/out/calls.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)
    builtins.__defib_switch__ = switch
    loader = importlib.machinery.SourceFileLoader
    plain = loader.source_to_code

    def source_to_code(self, data, path, *args, **kwargs):
        name = organ(path)
        if name:
            data = ast.fix_missing_locations(_Fitter(name).visit(ast.parse(data, path)))
        return plain(self, data, path, *args, **kwargs)

    loader.source_to_code = source_to_code
