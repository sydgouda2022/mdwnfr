"""Discover the editor package once for both worker roles and offline use."""
from pathlib import Path
import ast
import re

# The audit export of per-sign shape classifications is deliberately excluded.
DATA = ("artwork_catalog", "artwork_silhouettes", "glyph_geometry", "glyph_categories_unicode18")
MODULE = re.compile(r"(?:[A-Za-z_]\w*/)*[A-Za-z_]\w*\.py", re.ASCII)


def python_inventory(package: Path) -> list[str]:
    modules = set()
    for path in package.rglob("*.py"):
        name = path.relative_to(package).as_posix()
        if any(part.startswith((".", "test_", "__pycache__")) or part in ("tests", "qa")
               for part in Path(name).parts):
            continue
        if not MODULE.fullmatch(name):
            raise ValueError(f"Invalid module path {name}")
        modules.add(name)
    required = {"__init__.py", "api.py"}
    for name in modules:
        tree = ast.parse((package / name).read_text(encoding="utf-8"), filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level and node.module:
                base = Path(name).parents[node.level - 1]
                target = base.joinpath(*node.module.split("."))
                if (target / "__init__.py").as_posix() not in modules:
                    required.add(target.with_suffix(".py").as_posix())
    if missing := required - modules:
        raise ValueError(f"Missing editor modules {sorted(missing)}")
    data = [f"data/{key}.json" for key in DATA]
    for name in data:
        if not (package / name).is_file():
            raise ValueError(f"Missing editor data {name}")
    return sorted(modules) + data


def browser_inventory(dist: Path) -> list[str]:
    """Include new nested application modules and styles without caching the SW."""
    paths = []
    for path in dist.rglob("*"):
        if not path.is_file() or path.suffix not in {".js", ".mjs", ".css"}:
            continue
        rel = path.relative_to(dist)
        if rel.parts[0] in {"vendor", "core"} or rel.as_posix() == "sw.js":
            continue
        if any(part.startswith((".", "test_")) or part in {"tests", "qa", "node_modules"}
               for part in rel.parts):
            continue
        paths.append(rel.as_posix())
    return sorted(paths)
