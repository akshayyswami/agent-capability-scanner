"""A parsed project: its modules, functions and classes, and how imports resolve."""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from agent_capability_scanner.core.values import Site

MAX_FILE_BYTES = 1_000_000

FunctionNode = ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda


@dataclass(frozen=True)
class Skipped:
    """A file the analysis could not read, and why."""

    file: str
    line: int
    reason: str


@dataclass
class Module:
    name: str
    file: str
    tree: ast.Module
    is_package: bool

    @property
    def package(self) -> str:
        return self.name if self.is_package else self.name.rpartition(".")[0]


@dataclass
class FunctionInfo:
    qual: str
    name: str
    display: str
    file: str
    module: str
    node: FunctionNode
    cls: str | None
    parent: str | None
    locals: frozenset[str]
    declared_global: frozenset[str]
    declared_nonlocal: frozenset[str]
    is_generator: bool

    @property
    def site(self) -> Site:
        return Site(self.file, self.node.lineno, self.node.col_offset)

    def params(self) -> list[ast.arg]:
        args = self.node.args
        return [*args.posonlyargs, *args.args]


@dataclass
class ClassInfo:
    qual: str
    name: str
    file: str
    module: str
    node: ast.ClassDef
    parent: str | None
    fields: list[str] = field(default_factory=list)


def module_name(path: str) -> str:
    parts = path.removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


class Project:
    """Every module of the project, indexed for the analysis."""

    def __init__(self, files: Mapping[str, str]) -> None:
        self.modules: dict[str, Module] = {}
        self.aliases: dict[str, str] = {}
        self.functions: dict[str, FunctionInfo] = {}
        self.classes: dict[str, ClassInfo] = {}
        self.quals: dict[int, str] = {}
        self.skipped: list[Skipped] = []
        # Project base classes of each class, filled in once the class statement is run.
        self.base_quals: dict[str, tuple[str, ...]] = {}
        for path in sorted(files):
            self._add(path, files[path])
        # Every dotted prefix of a module name, so namespace packages resolve too.
        self.packages = {
            ".".join(m.name.split(".")[:depth])
            for m in self.modules.values()
            for depth in range(1, m.name.count(".") + 1)
        }

    def _add(self, path: str, source: str) -> None:
        if len(source.encode("utf-8", errors="replace")) > MAX_FILE_BYTES:
            self.skipped.append(Skipped(path, 0, f"file is larger than {MAX_FILE_BYTES} bytes"))
            return
        try:
            tree = ast.parse(source, filename=path)
        except (SyntaxError, ValueError) as error:
            line = getattr(error, "lineno", None) or 0
            self.skipped.append(Skipped(path, line, "could not parse the file"))
            return
        name = module_name(path)
        module = Module(name, path, tree, path.endswith("__init__.py"))
        self.modules[name] = module
        if name.startswith("src."):
            self.aliases[name.removeprefix("src.")] = name
        _Indexer(self, module).visit_module()

    def resolve(self, dotted: str) -> str | None:
        """Return the project module (or package) named `dotted`, if there is one."""
        if dotted in self.modules or dotted in self.packages:
            return dotted
        for alias, name in self.aliases.items():
            if dotted == alias or dotted.startswith(alias + "."):
                full = name + dotted.removeprefix(alias)
                if full in self.modules or full in self.packages:
                    return full
        return None

    def relative(self, module: Module, level: int, target: str | None) -> str:
        parts = module.package.split(".") if module.package else []
        if level > 1:
            parts = parts[: len(parts) - (level - 1)]
        if target:
            parts.append(target)
        return ".".join(parts)

    def mro(self, qual: str) -> list[str]:
        """Project classes in method resolution order, as far as names resolve."""
        return self._bases_closure(qual, set())

    def _bases_closure(self, qual: str, seen: set[str]) -> list[str]:
        if qual in seen or qual not in self.classes:
            return []
        seen.add(qual)
        order = [qual]
        for base in self.base_quals.get(qual, ()):
            order += [b for b in self._bases_closure(base, seen) if b not in order]
        return order


class _Indexer:
    """Give every function, lambda and class a qualified name and find its local names."""

    def __init__(self, project: Project, module: Module) -> None:
        self.project = project
        self.module = module

    def visit_module(self) -> None:
        self._walk(self.module.tree.body, prefix="", func=None, cls=None)

    def _walk(
        self, body: Iterable[ast.AST], prefix: str, func: str | None, cls: str | None
    ) -> None:
        for node in body:
            self._visit(node, prefix, func, cls)

    def _visit(self, node: ast.AST, prefix: str, func: str | None, cls: str | None) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for child in [*node.decorator_list, *_defaults(node), *_annotations(node)]:
                self._visit(child, prefix, func, cls)
            self._function(node, prefix + node.name, func, cls)
            return
        if isinstance(node, ast.Lambda):
            for default in _defaults(node):
                self._visit(default, prefix, func, cls)
            name = f"<lambda:{node.lineno}:{node.col_offset}>"
            self._function(node, prefix + name, func, None)
            return
        if isinstance(node, ast.ClassDef):
            for part in [*node.decorator_list, *node.bases, *node.keywords]:
                self._visit(part, prefix, func, cls)
            qual = f"{self.module.name}:{prefix}{node.name}"
            info = ClassInfo(qual, node.name, self.module.file, self.module.name, node, func)
            info.fields = [
                stmt.target.id
                for stmt in node.body
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
            ]
            self.project.classes[qual] = info
            self.project.quals[id(node)] = qual
            self._walk(node.body, f"{prefix}{node.name}.", func, qual)
            return
        for inner in ast.iter_child_nodes(node):
            self._visit(inner, prefix, func, cls)

    def _function(
        self, node: FunctionNode, display: str, parent: str | None, cls: str | None
    ) -> None:
        qual = f"{self.module.name}:{display}"
        scope = _Scope.of(node)
        info = FunctionInfo(
            qual=qual,
            name=display.rsplit(".", 1)[-1],
            display=display,
            file=self.module.file,
            module=self.module.name,
            node=node,
            cls=cls,
            parent=parent,
            locals=frozenset(scope.assigned - scope.globals - scope.nonlocals),
            declared_global=frozenset(scope.globals),
            declared_nonlocal=frozenset(scope.nonlocals),
            is_generator=scope.generator,
        )
        self.project.functions[qual] = info
        self.project.quals[id(node)] = qual
        body: list[ast.AST] = [node.body] if isinstance(node, ast.Lambda) else list(node.body)
        self._walk(body, display + ".", qual, None)


def _defaults(node: FunctionNode) -> list[ast.expr]:
    args = node.args
    return [*args.defaults, *(d for d in args.kw_defaults if d is not None)]


def _annotations(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    args = node.args
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    found = [a.annotation for a in every if a is not None and a.annotation is not None]
    return found + ([node.returns] if node.returns else [])


@dataclass
class _Scope:
    assigned: set[str] = field(default_factory=set)
    globals: set[str] = field(default_factory=set)
    nonlocals: set[str] = field(default_factory=set)
    generator: bool = False

    @classmethod
    def of(cls, node: FunctionNode) -> _Scope:
        scope = cls()
        args = node.args
        every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
        scope.assigned |= {a.arg for a in every if a is not None}
        body: list[ast.AST] = [node.body] if isinstance(node, ast.Lambda) else list(node.body)
        for child in body:
            scope._scan(child)
        return scope

    def _scan(self, node: ast.AST) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            self.assigned.add(node.name)
            for decorator in node.decorator_list:
                self._scan(decorator)
            return
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, ast.Global):
            self.globals |= set(node.names)
        elif isinstance(node, ast.Nonlocal):
            self.nonlocals |= set(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            self.assigned.add(node.id)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            for alias in node.names:
                self.assigned.add((alias.asname or alias.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar) and node.name:
            self.assigned.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            self.assigned.add(node.rest)
        elif isinstance(node, ast.Yield | ast.YieldFrom):
            self.generator = True
        for child in ast.iter_child_nodes(node):
            self._scan(child)
