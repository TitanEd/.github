"""
Load every module of the package in the running service, and every name a function imports when it is called.
Such an import fails only when somebody uses the function, so nothing else notices it.
"""

import ast
import importlib
import logging
import traceback

import django
from checks_common import SERVICE, give, left_out, needs_more, our_apps, relative, root, sources


def _belongs_here(path, apps):
    """An app of the other service cannot be loaded in this one."""
    top = root() / path.relative_to(root()).parts[0]
    return not (top / "apps.py").exists() or any(folder.is_relative_to(top) for folder in apps)


def _place_of(error, path):
    """The line of our file the error comes from, or the first line."""
    line = 1
    if isinstance(error, SyntaxError) and error.filename == str(path):
        return error.lineno or 1
    for frame in traceback.extract_tb(error.__traceback__):
        if frame.filename == str(path):
            line = frame.lineno
    return line


def _late_imports(tree):
    """Imports inside functions, without those that expect to fail."""
    optional = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Try) and any(_expects_no_module(handler) for handler in node.handlers):
            optional.update(id(one) for statement in node.body for one in ast.walk(statement))
    for function in ast.walk(tree):
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(function):
                if isinstance(node, (ast.Import, ast.ImportFrom)) and id(node) not in optional:
                    yield node


def _expects_no_module(handler):
    if handler.type is None:
        return True
    names = {name.id for name in ast.walk(handler.type) if isinstance(name, ast.Name)}
    return bool(names & {"ImportError", "ModuleNotFoundError", "Exception", "RuntimeError"})


def _missing(node, module):
    """Why an import would fail, or nothing."""
    if isinstance(node, ast.Import):
        wanted = [(alias.name, None) for alias in node.names]
    else:
        name = node.module or ""
        if node.level:
            package = module.__spec__.parent if module.__spec__ else module.__name__
            name = importlib.util.resolve_name("." * node.level + name, package)
        wanted = [(name, alias.name) for alias in node.names]
    for name, part in wanted:
        try:
            found = importlib.import_module(name)
        except Exception as error:  # noqa: BLE001 - whatever stops the import stops the function
            if not needs_more(error):
                yield f"{name} cannot be imported: {error}"
            return
        if part and part != "*" and not hasattr(found, part):
            try:
                importlib.import_module(f"{name}.{part}")
            except ModuleNotFoundError as error:
                if not needs_more(error):
                    yield f"{name} has no '{part}'."
            except Exception as error:  # noqa: BLE001
                yield f"{name}.{part} cannot be imported: {error}"


def main():
    logging.disable(logging.CRITICAL)
    problems = []
    try:
        django.setup()
        importlib.import_module(f"{SERVICE}.urls")
    except Exception as error:  # noqa: BLE001 - this is what the check is for
        frames = [frame for frame in traceback.extract_tb(error.__traceback__) if relative(frame.filename)]
        place = frames[-1] if frames else None
        problems.append(
            {
                "file": relative(place.filename) if place else "setup.py",
                "line": place.lineno if place else 1,
                "rule": "service-does-not-start",
                "message": f"{SERVICE.upper()} does not start: {type(error).__name__}: {error}",
            }
        )
        give({"problems": problems, "late": [], "loaded": [], "left_out": []})
        return
    apps, skipped = our_apps(), left_out()
    loaded, late = [], []
    for path, name in sources():
        if relative(path) in skipped or not _belongs_here(path, apps):
            continue
        try:
            module = importlib.import_module(name)
        except Exception as error:  # noqa: BLE001
            if needs_more(error):
                skipped.add(relative(path))
                continue
            problems.append(
                {
                    "file": relative(path),
                    "line": _place_of(error, path),
                    "rule": "module-does-not-load",
                    "message": f"This module does not load in {SERVICE.upper()}: {type(error).__name__}: {error}",
                }
            )
            continue
        loaded.append(relative(path))
        for node in _late_imports(ast.parse(path.read_text(encoding="utf-8"))):
            for why in _missing(node, module):
                late.append({"file": relative(path), "line": node.lineno, "message": why})
    give({"problems": problems, "late": late, "loaded": loaded, "left_out": sorted(skipped)})


if __name__ == "__main__":
    main()
