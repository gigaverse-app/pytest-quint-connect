"""Read a model that spans several Quint modules out of ``quint compile --target json --flatten=false``.

Quint resolves every name itself: the output's ``table`` maps the id of each reference (a type,
a definition, a parameter) to the definition it means, whatever ``import`` form brought it into
scope. :class:`Model` follows those ids, so two modules' same-named types stay apart and nothing
here re-implements Quint's scoping. What ``table`` does not say is which state variables a trace
holds under which name; :meth:`Model.variable` answers that from the import graph.

:class:`EventTracer` finds which action emits each event label. It follows the event record
through helper definitions and actions, and reports what it cannot follow instead of guessing.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import cache
from typing import Any

__all__ = ["CodegenError", "Emission", "EventTracer", "Model", "instance_text"]

Node = dict[str, Any]


class CodegenError(ValueError):
    """The model or manifest cannot be turned into a typed driver."""


def _children(node: Any) -> Iterable[Any]:
    if isinstance(node, dict):
        return node.values()
    return node if isinstance(node, list) else ()


def _is_action(declaration: Node) -> bool:
    return declaration["kind"] == "def" and declaration.get("qualifier") == "action"


def instance_text(declaration: Node) -> str:
    """An ``import M(C = 1) as I`` declaration, as its author wrote it (long expressions elided)."""
    overrides = ", ".join(
        f"{parameter['name']} = {value.get('value', value.get('name', '...'))}"
        for parameter, value in declaration["overrides"]
    )
    alias = declaration.get("qualifiedName")
    return f"import {declaration['protoName']}({overrides}){f' as {alias}' if alias else '.*'}"


class Model:
    """The compiled modules of one contract, seen from its main module."""

    def __init__(self, ir: Node) -> None:
        self.modules: dict[str, list[Node]] = {module["name"]: module["declarations"] for module in ir["modules"]}
        self.main: str = ir.get("main") or ""
        if self.main not in self.modules:
            raise CodegenError(f"Quint reported no main module {ir.get('main')!r}")
        self._table: dict[str, Node] = ir.get("table", {})
        self._types: dict[str, Node] = ir.get("types", {})
        self._declared = {item["id"]: item for declarations in self.modules.values() for item in declarations}
        self._module_of = {item["id"]: name for name, declarations in self.modules.items() for item in declarations}
        # module name -> the `import M(C = 1)` that instantiates it, itself or through a module it imports
        self.instanced: dict[str, Node] = {}
        # Modules reached by ordinary imports only, main first: their variables keep their bare names in traces.
        self.imported: list[str] = []
        self._reach(self.main, None)

    def _reach(self, name: str, instance: Node | None) -> None:
        """Follow imports. Quint copies whatever an instance imports, so everything below one is instanced."""
        if instance is None:
            if name in self.imported:
                return
            self.imported.append(name)
        elif name in self.instanced:
            return
        else:
            self.instanced[name] = instance
        # An export of a name that an import or instance here introduced adds nothing to following that one.
        introduced = {item["qualifiedName"] for item in self.modules[name] if item.get("qualifiedName")}
        introduced |= {item["protoName"] for item in self.modules[name] if item["kind"] == "instance"}
        for item in self.modules[name]:
            if item["kind"] not in ("import", "export", "instance") or item["protoName"] not in self.modules:
                continue
            if item["kind"] == "export" and item["protoName"] in introduced:
                continue
            self._reach(item["protoName"], instance or (item if item["kind"] == "instance" else None))

    @property
    def is_single_module(self) -> bool:
        return self.imported == [self.main] and not self.instanced

    def module_of(self, declaration: Node) -> str:
        return self._module_of[declaration["id"]]

    def is_top_level(self, definition: Node) -> bool:
        return definition["id"] in self._declared

    def definition(self, reference: Node) -> Node | None:
        """What Quint resolved this type name, value name or operator call to; ``None`` for a built-in."""
        entry = self._table.get(str(reference.get("id")))
        # The table's copy of a top-level definition drops its type annotation.
        return None if entry is None else self._declared.get(entry["id"], entry)

    def typedef(self, reference: Node) -> Node:
        """The ``type`` declaration that a type name means in the module that wrote it."""
        found = self.definition(reference)
        if found is None or found["kind"] != "typedef" or "type" not in found:
            raise CodegenError(f"unknown type {reference['name']!r}")
        return found

    def typedefs(self) -> list[Node]:
        return [
            item
            for declarations in self.modules.values()
            for item in declarations
            if item["kind"] == "typedef" and "type" in item
        ]

    def parameters(self, declaration: Node) -> list[tuple[str, Node]]:
        """An action's parameters and their types, annotated or inferred by Quint."""
        expression = declaration["expr"]
        if expression["kind"] != "lambda":
            return []
        names = [parameter["name"] for parameter in expression["params"]]
        annotation = declaration.get("typeAnnotation")
        if annotation is None:
            annotation = self._types.get(str(declaration["id"]), {}).get("type")
        if annotation is None or annotation.get("kind") != "oper":
            raise CodegenError(f"action {declaration['name']!r} has parameters but no operator type")
        return list(zip(names, annotation["args"], strict=True))

    def actions(self, name: str | None = None, *, instanced: bool = False) -> list[Node]:
        """Actions of the imported modules (and instantiated ones, on request), main's first."""
        modules = [*self.imported, *(module for module in self.instanced if instanced and module not in self.imported)]
        return [
            item
            for module in modules
            for item in self.modules[module]
            if _is_action(item) and name in (None, item["name"])
        ]

    def used_by(self, entry_points: Iterable[str]) -> set[int]:
        """Ids of every definition the named actions refer to, directly or through others."""
        seen: set[int] = set()
        queue: list[Any] = []

        def enter(definition: Node) -> None:
            if definition["id"] not in seen:
                seen.add(definition["id"])
                queue.append(definition.get("expr"))

        for name in entry_points:
            for action in self.actions(name.rsplit("::", 1)[-1]):
                enter(action)
        while queue:
            node = queue.pop()
            if isinstance(node, dict) and node.get("kind") in ("name", "app"):
                definition = self.definition(node)
                if definition is not None:
                    enter(definition)
            queue.extend(_children(node))
        return seen

    def variable(self, name: str, role: str, init: str) -> Node:
        """The declaration of the state variable a trace calls ``name``, or an error that says what to change.

        Quint 0.33 and 0.35 name a variable of an imported module plainly, whatever the import form. Each
        instance has its own copy, named ``main::instance::name`` unless it is re-exported.
        """
        found = [
            item
            for module in self.imported
            for item in self.modules[module]
            if item["kind"] == "var" and item["name"] == name
        ]
        if len(found) > 1:
            # Every variable in a trace is set by init; the others belong to modules imported for something else.
            live = self.used_by([init])
            found = [item for item in found if item["id"] in live] or found
        if len(found) == 1:
            return found[0]
        problem = f"{role} variable {name!r} is not a state variable of {self.main}"
        if found:
            modules = ", ".join(self.module_of(item) for item in found)
            raise CodegenError(
                f"{role} variable {name!r} is declared by several imported modules ({modules}), and a trace "
                "gives them one name; rename all but one"
            )
        bare = name.rsplit("::", 1)[-1]
        for module, instance in self.instanced.items():
            if any(item["kind"] == "var" and item["name"] == bare for item in self.modules[module]):
                raise CodegenError(
                    f"{problem}: module {module!r} declares it, but {self.module_of(instance)} instantiates that "
                    f"module with `{instance_text(instance)}`. codegen does not support state inside an instance. "
                    f"Declare the variable in a module that is imported without parameters, or write the driver by hand"
                )
        if bare != name and any(
            item["kind"] == "var" and item["name"] == bare for module in self.imported for item in self.modules[module]
        ):
            raise CodegenError(f"{problem}; traces name it {bare!r}, without the import's qualifier")
        raise CodegenError(problem)


# What the tracer knows about a Quint expression. `None` means it cannot tell.


@dataclass(frozen=True)
class _Text:
    """A string literal."""

    text: str


@dataclass(frozen=True)
class _Parameter:
    """Exactly the value of the traced action's own parameter, not something computed from it."""

    name: str


@dataclass(frozen=True)
class _Fields:
    """A record. A field that is absent here exists in the model but is unknown."""

    values: dict[str, "_Value"]


@dataclass(frozen=True)
class _OneOf:
    """The branches of a conditional that differ."""

    options: tuple["_Value", ...]


@dataclass(frozen=True)
class _Previous:
    """The event variable's value before the step: ``event' = event`` emits no label of its own."""


_Value = _Text | _Parameter | _Fields | _OneOf | _Previous | None


@dataclass
class _Frame:
    """What each parameter in scope is bound to, by the parameter's id, evaluated on demand."""

    parameters: Mapping[int, Callable[[], _Value]]
    definitions: dict[int, _Value] = field(default_factory=dict)


@dataclass(frozen=True)
class _Assignment:
    """One ``event' = value``, as seen from the action being traced."""

    value: _Value
    direct: bool  # a record literal in the action's own body


@dataclass(frozen=True)
class Emission:
    """An action that gives its event a label, and which event field carries each of its parameters."""

    action: Node
    sources: dict[str, str]  # parameter -> event field
    direct: bool


class EventTracer:
    """Follow ``event' = ...`` through helpers, back to the action where its label becomes known.

    ``action write(e) = event' = e`` has no label of its own. Each action that calls it with a record
    does, and that action's parameters are the ones a driver method takes. An action that calls one
    with a label (``step``, say) does not emit that label again.
    """

    def __init__(self, model: Model, event: Node, action_field: str) -> None:
        self._model = model
        self._event = event["id"]
        self._action_field = action_field
        self._traced: dict[int, list[_Assignment]] = {}
        self.labels: dict[str, list[Emission]] = {}
        self._helpers: set[int] = set()  # definitions whose callers may supply the label
        for action in model.actions():
            for assignment in self._trace(action):
                for label, fields in self._emissions(assignment.value) or ():
                    self.labels.setdefault(label, []).append(Emission(action, fields, assignment.direct))
        # Actions whose event label could not be determined. A helper's callers answer for it.
        self.unknown = [
            action
            for action in model.actions()
            if action["id"] not in self._helpers
            and any(self._emissions(assignment.value) is None for assignment in self._trace(action))
        ]

    def _emissions(self, value: _Value) -> list[tuple[str, dict[str, str]]] | None:
        """Each label an event value may carry, with its fields; ``None`` when a label is unknown."""
        found = []
        for option in value.options if isinstance(value, _OneOf) else (value,):
            if isinstance(option, _Previous):
                continue
            if not isinstance(option, _Fields):
                return None
            label = option.values.get(self._action_field)
            sources = {
                item.name: name
                for name, item in option.values.items()
                if isinstance(item, _Parameter) and name != self._action_field
            }
            for text in label.options if isinstance(label, _OneOf) else (label,):
                if not isinstance(text, _Text):
                    return None
                found.append((text.text, sources))
        return found

    def _trace(self, definition: Node) -> list[_Assignment]:
        """Every event assignment a top-level definition makes, in terms of its own parameters."""
        known = self._traced.get(definition["id"])
        if known is None:
            expression = definition["expr"]
            own = {
                item["id"]: cache(lambda name=item["name"]: _Parameter(name)) for item in expression.get("params", [])
            }
            known = self._traced[definition["id"]] = self._assignments(expression, _Frame(own))
        return known

    def _assignments(self, node: Any, frame: _Frame) -> list[_Assignment]:
        found: list[_Assignment] = []
        if isinstance(node, dict) and node.get("kind") == "app":
            if node["opcode"] == "assign":
                target, value = node["args"]
                definition = self._model.definition(target)
                if definition is None or definition["id"] != self._event:
                    return []
                direct = value["kind"] == "app" and value["opcode"] == "Rec"
                return [_Assignment(self._value(value, frame), direct)]
            called = self._model.definition(node)
            if called is not None and self._is_operator(called):
                found += self._called(called, node["args"], frame)
        if isinstance(node, dict) and node.get("kind") == "let" and self._is_operator(node["opdef"]):
            return self._assignments(node["expr"], frame)  # a local operator counts where it is called
        for child in _children(node):
            found += self._assignments(child, frame)
        return found

    def _called(self, called: Node, arguments: list[Node], frame: _Frame) -> list[_Assignment]:
        body = called["expr"]["expr"]
        if not self._model.is_top_level(called):
            return self._assignments(body, self._enter(called, arguments, frame))
        # The callee emits the labels it knows. Only those that depend on its arguments belong to the caller.
        own = self._trace(called)
        if all(self._emissions(assignment.value) is not None for assignment in own):
            return []
        self._helpers.add(called["id"])
        seen_from_here = self._assignments(body, self._enter(called, arguments, frame))
        return [
            _Assignment(here.value, direct=False)
            for there, here in zip(own, seen_from_here, strict=True)
            if self._emissions(there.value) is None
        ]

    @staticmethod
    def _is_operator(definition: Node) -> bool:
        return definition["kind"] == "def" and definition["expr"]["kind"] == "lambda"

    def _enter(self, called: Node, arguments: list[Node], frame: _Frame) -> _Frame:
        bound = {
            parameter["id"]: cache(lambda argument=argument: self._value(argument, frame))
            for parameter, argument in zip(called["expr"]["params"], arguments, strict=False)
        }
        return _Frame({**frame.parameters, **bound})

    def _value(self, node: Node, frame: _Frame) -> _Value:
        kind = node["kind"]
        if kind == "str":
            return _Text(node["value"])
        if kind == "let":
            return self._value(node["expr"], frame)
        if kind not in ("name", "app"):
            return None
        definition = self._model.definition(node)
        if kind == "app":
            if definition is None:
                return self._built_in(node["opcode"], node["args"], frame)
            if not self._is_operator(definition):
                return None
            return self._value(definition["expr"]["expr"], self._enter(definition, node["args"], frame))
        if definition is None:
            return None
        if definition["id"] == self._event:
            return _Previous()
        if definition["kind"] == "param":
            bound = frame.parameters.get(definition["id"])
            return bound() if bound is not None else None
        if definition["kind"] != "def" or self._is_operator(definition):
            return None
        if definition["id"] not in frame.definitions:
            frame.definitions[definition["id"]] = self._value(definition["expr"], frame)
        return frame.definitions[definition["id"]]

    def _built_in(self, opcode: str, arguments: list[Node], frame: _Frame) -> _Value:
        if opcode == "Rec":
            pairs = zip(arguments[0::2], arguments[1::2], strict=True)
            return _Fields({key["value"]: self._value(value, frame) for key, value in pairs})
        if opcode == "ite":
            return self._either(self._value(arguments[1], frame), self._value(arguments[2], frame))
        if opcode in ("with", "field") and arguments[1]["kind"] == "str":
            record, name = self._value(arguments[0], frame), arguments[1]["value"]
            options = record.options if isinstance(record, _OneOf) else (record,)
            fields = [option.values if isinstance(option, _Fields) else {} for option in options]
            if opcode == "field":
                results: list[_Value] = [values.get(name) for values in fields]
            else:
                replaced = self._value(arguments[2], frame)
                results = [_Fields({**values, name: replaced}) for values in fields]
            result = results[0]
            for other in results[1:]:
                result = self._either(result, other)
            return result
        return None

    def _either(self, one: _Value, other: _Value) -> _Value:
        """A conditional's value: what both branches agree on, kept apart only where their labels differ."""
        options: list[_Value] = []
        for value in (one, other):
            for option in value.options if isinstance(value, _OneOf) else (value,):
                for index, known in enumerate(options):
                    if option == known:
                        break
                    if (
                        isinstance(option, _Fields)
                        and isinstance(known, _Fields)
                        and option.values.get(self._action_field) == known.values.get(self._action_field)
                    ):
                        agreed = {k: v for k, v in known.values.items() if k in option.values and option.values[k] == v}
                        options[index] = _Fields(agreed)
                        break
                else:
                    options.append(option)
        return options[0] if len(options) == 1 else _OneOf(tuple(options))
