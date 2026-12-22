"""Generate a typed driver base class and observation types from a Quint model.

The generator reads ``quint compile --target json --flatten=false``: record and sum
typedefs become ``TypedDict`` classes, each declared action becomes an abstract
method with the action's own parameter names and types, and ``observe()`` returns
the type of the observed state. It never generates behavior: the subclass a person
writes still decides which real API each action calls and how state is read back.
"""

import json
import keyword
import os
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .cache import ir_cache_key, load_cached_ir, store_cached_ir
from .contract import Contract
from .quint import QuintError, QuintTool, _cache_root, _tool_identity, run
from .quint_ir import CodegenError, Emission, EventTracer, Model, instance_text
from .typed import codegen_fingerprint

__all__ = ["CodegenError", "compile_ir", "default_output", "generate_module"]

# Generated modules must not churn under whatever formatter and linter settings a consumer uses:
# `fmt: off` holds ruff and Black formatting at any line length, and the file-level noqa keeps lint quiet.
# The first line exempts the noqa itself: PGH004 (blanket noqa) under `--select ALL`, preview's RUF105
# (noqa instead of `ruff: file-ignore`, which has no blanket form) and RUF102 (a code this ruff does not know).
# Ruff older than RUF105 prints a warning about the unknown codes and still passes.
_TOOL_DIRECTIVES = ["# ruff: noqa: PGH004, RUF102, RUF105", "# ruff: noqa", "# fmt: off"]


def default_output(contract: Contract) -> Path:
    """Where ``codegen`` writes, and ``codegen --check`` compares, when no ``-o`` is given."""
    return contract.manifest.parent / f"{contract.module}_driver.py"


def compile_ir(
    contract: Contract,
    tool: QuintTool,
    logs: Path | None = None,
    *,
    use_cache: bool = True,
    cache_root: Path | None = None,
) -> dict[str, Any]:
    """Run ``quint compile`` and return its JSON intermediate representation (cached by model content)."""
    root = cache_root if cache_root is not None else _cache_root()
    key = ir_cache_key(contract, tool.version, tool_id=_tool_identity(tool, root)) if use_cache else ""
    if use_cache:
        cached = load_cached_ir(root, key)
        if cached is not None:
            return cached
    with tempfile.TemporaryDirectory(prefix="quint-codegen-") as directory:
        out = Path(directory) / "ir.json"
        log = (logs or Path(directory)) / "compile.log"
        compile_command = [
            *tool.command,
            "compile",
            str(contract.model),
            "--main",
            contract.module,
            "--target",
            "json",
            "--flatten=false",
            "--verbosity",
            "0",
            "--out",
            str(out),
        ]
        try:
            run(compile_command, log, cwd=contract.directory)
        except QuintError:
            # `quint compile` exits 1 without printing why. When the model is at fault, typecheck
            # raises instead, with Quint's diagnostic; otherwise the compile failure stands.
            run(
                [*tool.command, "typecheck", str(contract.model)],
                log.with_name("typecheck.log"),
                cwd=contract.directory,
            )
            raise
        ir: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))
        if use_cache:
            store_cached_ir(root, key, ir)
        return ir


def _q(text: str) -> str:
    """A double-quoted Python string literal, as ruff format writes it."""
    return json.dumps(text)


def _pascal(text: str) -> str:
    parts = re.split(r"[^0-9A-Za-z]+", text)
    name = "".join(part[:1].upper() + part[1:] for part in parts if part)
    if not name or name[0].isdigit():
        name = "Q" + name
    return name


def _identifier(text: str) -> str:
    name = re.sub(r"[^0-9A-Za-z_]", "_", text)
    if not name or name[0].isdigit():
        name = "_" + name
    if keyword.iskeyword(name):
        name += "_"
    return name


def _python_name(text: str) -> str:
    """A Quint name as a Python method or parameter name: ``touchGlobal`` becomes ``touch_global``."""
    return _identifier(re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", "_", text).lower())


def _strip_ids(node: Any) -> Any:
    if isinstance(node, dict):
        return {key: _strip_ids(value) for key, value in node.items() if key != "id"}
    if isinstance(node, list):
        return [_strip_ids(item) for item in node]
    return node


def _row(node: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    row = node["fields"]
    if row.get("other", {}).get("kind") not in (None, "empty"):
        raise CodegenError(f"open rows (row polymorphism) cannot be generated: {json.dumps(_strip_ids(node))}")
    return [(item["fieldName"], item["fieldType"]) for item in row["fields"]]


@dataclass
class _Emitter:
    model: Model
    classes: list[str] = field(default_factory=list)
    names: dict[str, str] = field(default_factory=dict)  # structural key -> Python name
    taken: set[str] = field(default_factory=set)
    imports: set[str] = field(default_factory=set)
    typing: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        for typedef in self.model.typedefs():
            if typedef["type"]["kind"] in ("rec", "sum"):
                self.names.setdefault(self._key(typedef["type"]), _pascal(typedef["name"]))
        self.taken.update(self.names.values())

    def separate_same_names(self, roots: list[dict[str, Any]]) -> None:
        """Put the module in front of a name that two different types, both reached from ``roots``, would share."""
        sharing: dict[str, dict[str, str]] = {}  # Python name -> structural key -> module
        seen: set[int] = set()
        queue: list[Any] = list(reversed(roots))
        while queue:
            node = queue.pop()
            if isinstance(node, list):
                queue.extend(reversed(node))
            elif isinstance(node, dict) and node.get("kind") == "const":
                typedef = self.model.typedef(node)
                if typedef["id"] not in seen:
                    seen.add(typedef["id"])
                    key = self._key(typedef["type"])
                    if key in self.names:
                        sharing.setdefault(self.names[key], {}).setdefault(key, self.model.module_of(typedef))
                    queue.append(typedef["type"])
            elif isinstance(node, dict):
                queue.extend(reversed(node.values()))
        for name, keys in sharing.items():
            if len(keys) > 1:
                for key, module in keys.items():
                    self.names[key] = self._fresh(_pascal(module) + name)

    def _identified(self, node: Any) -> Any:
        """``node`` without source ids, and with each type name replaced by the declaration it means."""
        if isinstance(node, dict):
            if node.get("kind") == "const":
                meant = self.model.definition(node)
                return {"kind": "const", "declaration": node["name"] if meant is None else meant["id"]}
            return {key: self._identified(value) for key, value in node.items() if key != "id"}
        if isinstance(node, list):
            return [self._identified(item) for item in node]
        return node

    def _key(self, node: dict[str, Any]) -> str:
        return json.dumps(self._identified(node), sort_keys=True)

    def _fresh(self, hint: str) -> str:
        name = _pascal(hint)
        candidate, counter = name, 2
        while candidate in self.taken:
            candidate, counter = f"{name}{counter}", counter + 1
        self.taken.add(candidate)
        return candidate

    def annotation(self, node: dict[str, Any], hint: str) -> str:
        kind: str = node["kind"]
        if kind in ("int", "bool", "str"):
            return kind
        if kind == "const":
            typedef = self.model.typedef(node)
            return self.annotation(typedef["type"], typedef["name"])
        if kind == "list":
            return f"list[{self.annotation(node['elem'], hint + 'Item')}]"
        if kind == "set":
            self.imports.add("from collections.abc import Set as AbstractSet")
            return f"AbstractSet[{self.annotation(node['elem'], hint + 'Item')}]"
        if kind == "fun":
            self.imports.add("from collections.abc import Mapping")
            key = self.annotation(node["arg"], hint + "Key")
            value = self.annotation(node["res"], hint + "Value")
            return f"Mapping[{key}, {value}]"
        if kind == "tup":
            items = [self.annotation(item, f"{hint}{index}") for index, (_, item) in enumerate(_row(node))]
            return f"tuple[{', '.join(items)}]" if items else "tuple[()]"
        if kind == "rec":
            return self._named(node, hint, self._record)
        if kind == "sum":
            return self._named(node, hint, self._sum)
        raise CodegenError(f"cannot generate a Python type for Quint type kind {kind!r} ({hint})")

    def _named(self, node: dict[str, Any], hint: str, build: Any) -> str:
        key = self._key(node)
        name = self.names.get(key)
        if name is None:
            name = self.names[key] = self._fresh(hint)
        if name not in self._built:
            self._built.add(name)
            build(node, name)
        return name

    _built: set[str] = field(default_factory=set)

    def _typed_dict(self, name: str, fields: list[tuple[str, str]]) -> None:
        self.typing.add("TypedDict")
        if all(key.isidentifier() and not keyword.iskeyword(key) for key, _ in fields):
            body = "\n".join(f"    {key}: {value}" for key, value in fields) or "    pass"
            self.classes.append(f"class {name}(TypedDict):\n{body}")
        else:
            entries = ", ".join(f"{_q(key)}: {value}" for key, value in fields)
            self.classes.append(f"{name} = TypedDict({_q(name)}, {{{entries}}})")

    def _record(self, node: dict[str, Any], name: str) -> None:
        fields = [(key, self.annotation(value, name + _pascal(key))) for key, value in _row(node)]
        self._typed_dict(name, fields)

    def _sum(self, node: dict[str, Any], name: str) -> None:
        self.typing.add("Literal")
        members = []
        for tag, payload in _row(node):
            member = self._fresh(name + _pascal(tag))
            unit = payload["kind"] == "tup" and not _row(payload)
            if unit:
                self.typing.add("NotRequired")
                fields = [("tag", f"Literal[{_q(tag)}]"), ("value", "NotRequired[tuple[()] | None]")]
            else:
                fields = [("tag", f"Literal[{_q(tag)}]"), ("value", self.annotation(payload, member + "Value"))]
            self._typed_dict(member, fields)
            members.append(member)
        self.classes.append(f"{name} = {' | '.join(members)}")


_LITERAL_LABEL = (
    "Write the label as a string literal, in the action's event' record or in the call to the helper that builds it."
)


@dataclass
class _Actions:
    """Find the Quint action behind each manifest action, and the event field that carries each parameter."""

    contract: Contract
    model: Model
    emitter: _Emitter
    event_fields: list[str]
    tracer: EventTracer | None  # None under the mbt convention, whose traces name the action itself

    def resolve(self, label: str) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """The action (``None``: only a label) and its parameter -> event field."""
        if self.tracer is None:
            return self._named(label), {}
        emissions = self.tracer.labels.get(label, [])
        if self.model.is_single_module:
            return self._resolve_in_one_module(label, emissions)
        if emissions:
            emission = self._agreed(label, emissions)
            for name, _ in self.model.parameters(emission.action):
                if name not in emission.sources:
                    raise self.uncarried(emission.action, label, name)
            return emission.action, emission.sources
        named = self._named(label)
        if named is not None and self.model.parameters(named):
            raise CodegenError(
                f"no event record labelled {label!r} was found, so the parameters of action {self._described(named)} "
                f"cannot be matched to event fields. {_LITERAL_LABEL}"
            )
        if named is None:
            problem = f"no action was found that labels its event {label!r}"
            if not self.tracer.unknown:
                raise CodegenError(f"{problem}. Emit it from an action, or remove it from the manifest's actions")
            places = ", ".join(self._described(action) for action in self.tracer.unknown)
            raise CodegenError(f"{problem}, and the label set by {places} could not be determined. {_LITERAL_LABEL}")
        return named, {}

    def _resolve_in_one_module(
        self, label: str, emissions: list[Emission]
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        """As above, but a parameter no field is seen to carry is still read from the field of its own name.

        Drivers generated from one-module specs have always worked that way, and must not change.
        """
        direct = [emission for emission in emissions if emission.direct]
        named = self._named(label)
        if direct:
            emission = self._agreed(label, direct)
        elif len(emissions) == 1 and (named is None or named is emissions[0].action):
            emission = emissions[0]
            parameters = {name for name, _ in self.model.parameters(emission.action)}
            if named is None and parameters != emission.sources.keys():
                return None, {}
        else:
            return named, {}
        return emission.action, emission.sources

    def uncarried(self, action: dict[str, Any], label: str, name: str) -> CodegenError:
        parameters = ", ".join(parameter for parameter, _ in self.model.parameters(action))
        same_name = f"Field {name!r} is given another value there. " if name in self.event_fields else ""
        return CodegenError(
            f"action {action['name']}({parameters}) labelled {label!r}: "
            f"parameter {name!r} is not carried by any field of the event record {self.event_fields}. {same_name}"
            "Assign it to an event field in the action's event' record."
        )

    def _agreed(self, label: str, emissions: list[Emission]) -> Emission:
        """The emission of ``label``, when every action that emits it takes the same arguments."""
        last = emissions[-1]
        for other in emissions[:-1]:
            if (
                other.action["name"] != last.action["name"]
                or other.sources != last.sources
                or self._signature(other.action) != self._signature(last.action)
            ):
                raise CodegenError(
                    f"event label {label!r} is emitted by actions {self._described(other.action)} and "
                    f"{self._described(last.action)} with different arguments; give each its own label"
                )
        return last

    def _named(self, name: str) -> dict[str, Any] | None:
        """The action called ``name``. Modules may each have one, as long as they take the same parameters."""
        found = self.model.actions(name, instanced=self.tracer is None)
        if len({self._signature(action) for action in found}) > 1:
            used = self.model.used_by([self.contract.init, self.contract.step])
            found = [action for action in found if action["id"] in used] or found
            if len({self._signature(action) for action in found}) > 1:
                places = ", ".join(self._described(action) for action in found)
                raise CodegenError(f"actions {places} have one name but different parameters; rename all but one")
        return found[0] if found else None

    def _signature(self, action: dict[str, Any]) -> tuple[tuple[str, str], ...]:
        return tuple((name, self.emitter._key(node)) for name, node in self.model.parameters(action))

    def _described(self, action: dict[str, Any]) -> str:
        """The action's name, and its module when the model has more than one."""
        where = "" if self.model.is_single_module else f" (module {self.model.module_of(action)})"
        return f"{action['name']!r}{where}"


def _header(contract: Contract) -> list[str]:
    """The manifest's ``codegen_header`` lines (a license notice, say), checked to be comments only."""
    if contract.codegen_header is None:
        return []
    text = contract.codegen_header.read_text(encoding="utf-8").replace("\r\n", "\n").strip("\n")
    lines = text.split("\n") if text else []
    for number, line in enumerate(lines, start=1):
        if line.strip() and not line.lstrip().startswith("#"):
            raise CodegenError(
                f"{contract.codegen_header}:{number}: codegen_header may hold only comment lines (starting with #) "
                f"and blank lines, so the generated module carries no code of its own; got {line!r}"
            )
    return lines


def _variable(model: Model, contract: Contract, name: str, role: str) -> dict[str, Any]:
    return model.variable(name, role, contract.init)


def generate_module(contract: Contract, ir: dict[str, Any], *, output: Path, class_name: str | None = None) -> str:
    """Return the source of the generated module for ``contract``."""
    model = Model(ir)
    observations = {name: _variable(model, contract, name, "observed") for name in contract.observe}

    event_fields: list[str] = []
    tracer = None
    if contract.convention == "event":
        event = _variable(model, contract, contract.event, "event")
        instance = model.instanced.get(model.module_of(event))
        if instance is not None:
            raise CodegenError(
                f"event variable {contract.event!r} belongs to module {model.module_of(event)!r}, which is both imported "
                f"and part of the instance `{instance_text(instance)}`; codegen cannot tell the two event histories "
                "apart. Keep the event variable out of the instantiated module"
            )
        event_type = event["typeAnnotation"]
        while event_type["kind"] == "const":
            event_type = model.typedef(event_type)["type"]
        if event_type["kind"] != "rec":
            raise CodegenError(f"event variable {contract.event!r} must be a record")
        event_fields = sorted({key for key, _ in _row(event_type)} - {contract.action_field})
        tracer = EventTracer(model, event, contract.action_field)

    emitter = _Emitter(model)
    actions = _Actions(contract, model, emitter, event_fields, tracer)
    resolved = {action: actions.resolve(action) for action in contract.actions}
    parameters = {
        action: model.parameters(declaration) if declaration is not None else []
        for action, (declaration, _) in resolved.items()
    }
    emitter.separate_same_names(
        [
            *(variable["typeAnnotation"] for variable in observations.values()),
            *(node for items in parameters.values() for _, node in items),
        ]
    )
    if contract.observe_single:
        name = contract.observe[0]
        observed = emitter.annotation(observations[name]["typeAnnotation"], name)
    else:
        fields = [(name, emitter.annotation(node["typeAnnotation"], name)) for name, node in observations.items()]
        observed = emitter._fresh("Observation")
        emitter._typed_dict(observed, fields)

    methods = []
    table: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {}
    used: set[str] = {"observe", "step", "close", "check_contract"}
    for action in contract.actions:
        method = _python_name(action)
        if method in used:
            raise CodegenError(f"action {action!r} maps to the reserved or duplicate method name {method!r}")
        used.add(method)
        declaration, sources = resolved[action]
        bindings: list[tuple[str, str, str]] = []
        for name, node in parameters[action]:
            source = sources.get(name, name)
            if declaration is not None and tracer is not None and source not in event_fields:
                raise actions.uncarried(declaration, action, name)
            python = _python_name(name)
            if python in (bound for bound, _, _ in bindings):
                raise CodegenError(f"action {action!r}: two parameters map to the Python name {python!r}")
            bindings.append((python, source, emitter.annotation(node, f"{action}_{name}")))
        table[action] = (method, tuple((name, source) for name, source, _ in bindings))
        signature = ", ".join(["self", *(f"{name}: {annotation}" for name, _, annotation in bindings)])
        boundary = contract.actions[action].replace("\\", "\\\\").replace('"', '\\"')
        if declaration is None:
            origin = "  (event label with no Quint action)"
        elif declaration["name"] != action:
            origin = f"  (Quint action {declaration['name']})"
        else:
            origin = ""
        methods.append(f'    @abstractmethod\n    def {method}({signature}) -> None:\n        """{boundary}{origin}"""')

    class_name = class_name or _pascal(contract.name) + "Driver"
    # Recorded relative to the generated file, so the module is identical wherever codegen runs.
    manifest = Path(os.path.relpath(contract.manifest, output.resolve().parent)).as_posix()
    words = ["pytest-quint-connect", "codegen", manifest]
    if output.resolve() != default_output(contract).resolve():
        words += ["-o", output.name]
    command = shlex.join(words)
    typing_names = sorted(emitter.typing)
    imports = ["from abc import abstractmethod", *sorted(emitter.imports)]
    if typing_names:
        imports.append(f"from typing import {', '.join(typing_names)}")
    lines = [
        *_header(contract),
        *_TOOL_DIRECTIVES,
        f'"""Typed driver base for the Quint contract {_q(contract.name)} ({contract.model.name}).',
        "",
        "Generated by pytest-quint-connect. Do not edit. Regenerate from this directory with:",
        "",
        f"    {command}",
        '"""',
        "",
        *imports,
        "",
        "from pytest_quint_connect.typed import ActionDriver",
        "",
        "",
    ]
    for block in emitter.classes:
        lines += [block, "", ""]
    rows = []
    for action, (method, params) in table.items():
        pairs = [f"({_q(name)}, {_q(source)})" for name, source in params]
        names = pairs[0] + "," if len(pairs) == 1 else ", ".join(pairs)
        rows.append(f"        {_q(action)}: ({_q(method)}, ({names})),")
    lines += [
        f"class {class_name}(ActionDriver):",
        '    """Subclass this, implement each action against the real code, and read state back in observe()."""',
        "",
        f"    __quint_contract__ = {_q(contract.name)}",
        f"    __quint_fingerprint__ = {_q(codegen_fingerprint(contract))}",
        f"    __quint_codegen_command__ = {_q(command)}",
        "    __quint_actions__ = {",
        *rows,
        "    }",
        "",
        "\n\n".join(methods),
        "",
        "    @abstractmethod",
        f"    def observe(self) -> {observed}:",
        f'        """Read the implementation\'s state back as {observed}."""',
        "",
    ]
    return "\n".join(lines)
