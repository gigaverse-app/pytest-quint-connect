"""The contract manifest: which Quint model to run, how to read its traces, and what is required.

A manifest is a JSON file. Paths in it are relative to ``root``, which is itself
relative to the manifest's directory (default: the manifest's directory).
See ``docs/manifest.md`` for every field.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

__all__ = [
    "Bounds",
    "Bug",
    "Contract",
    "ContractError",
    "Mutant",
    "declared_cases",
    "hash_files",
    "load_contract",
    "sha256_file",
    "walk_files",
]

DEFAULT_QUINT_VERSION = "0.35.0"

_REQUIRED = {"version", "module", "model", "invariant", "actions", "bounds"}
_OPTIONAL = {
    "name",
    "root",
    "witnesses",
    "mutants",
    "bugs_found",
    "convention",
    "event",
    "action_field",
    "observe",
    "mbt",
    "init",
    "step",
    "backend",
    "quint_version",
    "historical",
    "historical_sha256",
    "sources",
    "attest",
    "description",
    "limits",
    "invariant_meaning",
    "views",
    "questions",
    "codegen_header",
}


class ContractError(ValueError):
    """The manifest is malformed, incomplete or refers to missing files."""


@dataclass(frozen=True)
class Bounds:
    seed: int
    max_samples: int
    max_steps: int
    n_traces: int


def _declared(item: object) -> dict[str, Any]:
    """A manifest object's fields, without the optional ones it left out."""
    return {key: value for key, value in asdict(item).items() if value is not None}


@dataclass(frozen=True)
class Mutant:
    """A deliberate fault the driver factory builds from ``HistoryContext.mutant``; ``description`` says what it does."""

    name: str
    description: str | None = None

    def as_json(self) -> dict[str, Any]:
        return _declared(self)


@dataclass(frozen=True)
class Bug:
    """A real defect this contract found and that was fixed: the manifest's ``bugs_found`` entry.

    ``mutant`` names the mutant that reintroduces it. Every history is replayed through that
    mutant, so the receipt can say how many diverge; the rest of the entry is declared.
    """

    summary: str
    fixed_in: str
    found_by: str | None = None
    regression_test: str | None = None
    mutant: str | None = None

    def as_json(self) -> dict[str, Any]:
        return _declared(self)


@dataclass(frozen=True)
class Attestation:
    """Require every imported module of ``package`` to come from ``source``."""

    package: str
    source: Path


@dataclass(frozen=True)
class Views:
    """What reports show of the model: facts by the name a reader knows them by, and where the model keeps each.

    ``lifecycles`` maps a fact to follow from state to state to the facts shown beside it, and ``answer`` is the
    fact that is only the latest call's reply, such as ``accepted``, rather than something that stays true.
    """

    facts: Mapping[str, str]
    lifecycles: Mapping[str, tuple[str, ...]]
    answer: str | None


Answer = bool | int | str | list[bool] | list[int] | list[str]


@dataclass(frozen=True)
class Question:
    question: str
    setup: str
    ask: str
    unit: str
    accepted: Answer
    kind: str = "rule"
    state: str | None = None
    context: str | None = None
    story: str | None = None

    def as_json(self) -> dict[str, Any]:
        return {k: v for k, v in _declared(self).items() if k not in {"ask", "setup"}}

    def display(self, value: Answer) -> str:
        return display_answer(self.unit, value)


def display_answer(unit: str, value: Answer) -> str:
    if isinstance(value, list):
        return ", ".join(display_answer("boolean" if isinstance(item, bool) else "", item) for item in value) or "none"
    if unit == "cents":
        amount = abs(int(value))
        return f"{'-' if int(value) < 0 else ''}${amount // 100}.{amount % 100:02d}"
    if unit == "boolean":
        return "Yes" if value else "No"
    return str(value)


_ANSWER_TYPES = {"boolean": bool, "cents": int, "count": int, "text": str}
_UNITS = {bool: "boolean", int: "count", str: "text"}


def _unit(accepted: object) -> str | None:
    """The kind of answer an accepted value asks for; None when it is no answer. Only an empty list says nothing more."""
    if not isinstance(accepted, list):
        return _UNITS.get(type(accepted))
    kinds = {_UNITS.get(type(item)) for item in accepted}
    if not kinds:
        return "list"
    kind = kinds.pop()
    return None if kinds or kind is None else f"{kind} list"


def is_answer(unit: str, value: object) -> bool:
    """Whether ``value`` is the kind of answer ``unit`` names. Python's True == 1 must never pass for a number."""
    if not unit.endswith("list"):
        return type(value) is _ANSWER_TYPES.get(unit)
    return isinstance(value, list) and (unit == "list" or _unit(value) in (unit, "list"))


def _questions(raw: object, witnesses: tuple[str, ...]) -> dict[str, Question]:
    if not isinstance(raw, dict):
        raise ContractError("questions must map stable names to questions")
    result = {}
    for name, item in raw.items():
        if not name or not isinstance(item, dict):
            raise ContractError("each question needs a name and an object")
        fields = dict(item)
        accepted = fields.pop("accepted", None)
        what = f"questions.{name}"
        labels = _strings(fields, ("question", "setup", "ask"), ("state", "context", "story", "unit", "kind"), what)
        if "story" in labels and labels["story"] not in witnesses:
            raise ContractError(f"{what}.story must name a witness")
        if labels.get("kind", "rule") not in ("rule", "simplification", "gap", "author"):
            raise ContractError(f"{what}.kind must be rule, simplification, gap or author")
        if "unit" in labels and labels["unit"] != "cents":
            raise ContractError(f"{what}.unit may only be cents. Omit it for other answers")
        unit = _unit(accepted)
        if unit is None or ("unit" in labels and unit != "count"):
            raise ContractError(
                f"{what} needs a matching accepted answer (Boolean, integer, text, a list of one of those, or integer cents)"
            )
        labels.setdefault("unit", unit)
        result[name] = Question(accepted=accepted, **labels)
    return result


@dataclass(frozen=True)
class Contract:
    """A validated manifest."""

    name: str
    manifest: Path
    root: Path
    module: str
    model: Path
    invariant: str
    actions: Mapping[str, str]
    bounds: Bounds
    witnesses: tuple[str, ...]
    mutant_specs: tuple[Mutant, ...]
    bugs_found: tuple[Bug, ...]
    convention: str
    event: str
    action_field: str
    observe: tuple[str, ...]
    observe_single: bool
    mbt: bool
    init: str
    step: str
    backend: str
    quint_version: str
    historical: Path | None
    historical_sha256: str | None
    sources: tuple[Path, ...]
    attest: Attestation | None
    limits: tuple[str, ...]
    # Comment lines ``codegen`` writes first, such as a license notice; never part of the fingerprint.
    codegen_header: Path | None = None
    # What the invariant means, in the author's words, for reports.
    invariant_meaning: str | None = None
    description: str | None = None
    # What reports show a reviewer of the model itself; the driver is never compared on it.
    views: Views | None = None
    questions: Mapping[str, Question] = field(default_factory=dict)

    @property
    def mutants(self) -> tuple[str, ...]:
        """Mutant names in manifest order: what ``HistoryContext.mutant`` and case ids carry."""
        return tuple(mutant.name for mutant in self.mutant_specs)

    def bug_reintroduced_by(self, mutant: str) -> Bug | None:
        """The found bug this mutant reintroduces, if any: such a mutant replays every history."""
        # dry-lint: distinct-from src/pytest_quint_connect/report.py::_catch_of
        # This reads the manifest's declared bugs to decide how a mutant replays; _catch_of reads one test's
        # recorded mutant outcome from a receipt. Reports are built from receipts only and never load a Contract.
        return next((bug for bug in self.bugs_found if bug.mutant == mutant), None)

    @property
    def directory(self) -> Path:
        return self.manifest.parent

    def case_ids(self) -> list[str]:
        """Every case a complete run of this contract executes, in order."""
        return declared_cases(self.witnesses, self.bounds.n_traces, self.mutants, questions=bool(self.questions))

    def provenance_files(self) -> list[Path]:
        files = [self.manifest, self.model, *self.sources]
        if self.historical is not None:
            files.append(self.historical)
        return files

    def fingerprints(self) -> dict[str, str]:
        return hash_files(self.provenance_files(), self.root)

    def check_historical(self) -> None:
        if self.historical is None:
            return
        digest = sha256_file(self.historical)
        if digest != self.historical_sha256:
            raise ContractError(
                f"historical model changed: {self.historical} has SHA-256 {digest}, "
                f"the manifest pins {self.historical_sha256}"
            )


def declared_cases(
    witnesses: Iterable[str], n_traces: int, mutants: Iterable[str], *, questions: bool = False
) -> list[str]:
    """The case ids a manifest declares: a complete run executes each of them. Receipts record all three inputs."""
    return (
        [f"witness-{name}" for name in witnesses]
        + [f"sample-{index}" for index in range(n_traces)]
        + [f"mutant-{name}" for name in mutants]
        + ["coverage"]
        + (["questions"] if questions else [])
    )


def sha256_file(path: Path, *, normalize_newlines: bool = False) -> str:
    """Return the SHA-256 hex digest of ``path`` (optionally normalizing CRLF to LF)."""
    data = path.read_bytes()
    if normalize_newlines:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def hash_files(paths: Iterable[Path], root: Path, *, normalize_newlines: bool = False) -> dict[str, str]:
    """Map each path's POSIX display path relative to ``root`` to its SHA-256 hex digest."""
    return {display_path(path, root): sha256_file(path, normalize_newlines=normalize_newlines) for path in paths}


def display_path(path: Path, root: Path) -> str:
    """``path`` relative to ``root`` in POSIX form when it lies inside ``root``, else absolute.

    Receipts and reports name files this way so they read the same on every machine.
    """
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def walk_files(
    directory: Path,
    *,
    predicate: Callable[[Path], bool],
    skip_dirs: frozenset[str] = frozenset(),
) -> list[Path]:
    """Recursively collect files under ``directory`` matching ``predicate``, skipping symlinks, hidden dirs, and ``skip_dirs``."""
    collected: list[Path] = []
    stack: list[Path] = [directory.resolve()]
    visited_dirs: set[Path] = set()
    while stack:
        current = stack.pop()
        if current in visited_dirs:
            continue
        visited_dirs.add(current)
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if entry.is_symlink() or entry.name in skip_dirs or entry.name.startswith("."):
                    continue
                stack.append(entry.resolve())
            elif predicate(entry):
                collected.append(entry.resolve())
    return collected


def _string(data: Mapping[str, Any], key: str, default: str | None = None) -> str:
    value = data.get(key, default)
    if not isinstance(value, str) or not value:
        raise ContractError(f"manifest field {key!r} must be a non-empty string")
    return value


def _names(data: Mapping[str, Any], key: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise ContractError(f"manifest field {key!r} must be a list of names")
    if len(set(value)) != len(value):
        raise ContractError(f"manifest field {key!r} repeats a name")
    return tuple(value)


def _strings(value: object, required: tuple[str, ...], optional: tuple[str, ...], what: str) -> dict[str, str]:
    """An object with every ``required`` field, no field outside ``optional``, each a non-empty string."""
    if not isinstance(value, dict) or not set(required) <= set(value) <= {*required, *optional}:
        allowed = f"; optional {list(optional)}" if optional else ""
        raise ContractError(f"{what} must be an object with the fields {list(required)}{allowed}")
    if not all(isinstance(item, str) and item for item in value.values()):
        raise ContractError(f"{what}: every field must be a non-empty string")
    return value


def _mutant(entry: object) -> Mutant:
    """A ``mutants`` entry: a name, or ``{"name", "description"}``."""
    if isinstance(entry, str) and entry:
        return Mutant(entry)
    if not isinstance(entry, dict):
        raise ContractError(f"a mutants entry must be a name or an object, got {entry!r}")
    return Mutant(**_strings(entry, ("name", "description"), (), f"mutant {entry.get('name')!r}"))


def _mutants(data: Mapping[str, Any]) -> tuple[Mutant, ...]:
    value = data.get("mutants", [])
    if not isinstance(value, list):
        raise ContractError("manifest field 'mutants' must be a list of names or mutant objects")
    mutants = tuple(_mutant(entry) for entry in value)
    if len({mutant.name for mutant in mutants}) != len(mutants):
        raise ContractError("manifest field 'mutants' repeats a name")
    return mutants


def _bugs(data: Mapping[str, Any], mutants: tuple[str, ...]) -> tuple[Bug, ...]:
    """``bugs_found``: each ``{"summary", "fixed_in", "found_by"?, "regression_test"?, "mutant"?}``."""
    value = data.get("bugs_found", [])
    if not isinstance(value, list):
        raise ContractError("manifest field 'bugs_found' must be a list of objects")
    fields = ("found_by", "regression_test", "mutant")
    bugs = tuple(Bug(**_strings(entry, ("summary", "fixed_in"), fields, "a bugs_found entry")) for entry in value)
    claimed = [bug.mutant for bug in bugs if bug.mutant is not None]
    undeclared = sorted(set(claimed) - set(mutants))
    if undeclared:
        raise ContractError(f"bugs_found names undeclared mutants {undeclared}; declare them in 'mutants'")
    if len(set(claimed)) != len(claimed):
        raise ContractError("two bugs_found entries name the same mutant")
    return bugs


def _positive(bounds: Mapping[str, Any], key: str, *, minimum: int = 1) -> int:
    value = bounds.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ContractError(f"bounds.{key} must be an integer >= {minimum}")
    return value


# `variable.field`, then any `[]` (this element), `[0]` (a position) or `[other.path]` (what that path holds).
_FACT = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*|\[\d*\])*")


def _fact_path(path: str) -> bool:
    """Whether ``path`` is one a view can follow; an index may itself be such a path, one level deep."""
    return bool(_FACT.fullmatch(re.sub(r"\[([^\[\]]*(?:\[\d*\][^\[\]]*)*)\]", _checked_index, path)))


def _checked_index(match: re.Match[str]) -> str:
    inner = match.group(1)
    return "[]" if not inner or inner.isdigit() or _FACT.fullmatch(inner) else "?"


def _views(value: object) -> Views:
    """The manifest's ``views``, checked for names only: whether a path exists is known once Quint has run."""
    if not isinstance(value, dict) or not set(value) <= {"facts", "lifecycles", "answer"}:
        raise ContractError("views must be an object with 'facts', and optionally 'lifecycles' and 'answer'")
    facts = value.get("facts")
    if not isinstance(facts, dict) or not facts:
        raise ContractError(
            "views.facts must map each fact's name to where the model keeps it, such as 'observed.status'"
        )
    for name, path in facts.items():
        if not isinstance(path, str) or not _fact_path(path):
            raise ContractError(
                f"views.facts {name!r} is {path!r}; write a path such as 'observed.status', 'holds[].status' for "
                "every element, or 'fined[holds[].reader]' for what an element points at"
            )
    lifecycles = value.get("lifecycles", {})
    if not isinstance(lifecycles, dict) or not all(isinstance(shown, list) for shown in lifecycles.values()):
        raise ContractError("views.lifecycles must map a fact's name to the list of facts shown beside it")
    answer = value.get("answer")
    for name in [
        *lifecycles,
        *(name for shown in lifecycles.values() for name in shown),
        *([answer] if answer else []),
    ]:
        if not isinstance(name, str) or name not in facts:
            raise ContractError(f"views names {name!r}, which is not in views.facts {sorted(facts)}")
    if answer in lifecycles:
        raise ContractError(f"views.answer {answer!r} has no lifecycle: it is the reply to a step, not a state")
    for fact, shown in lifecycles.items():
        for name in shown:
            if name in (fact, answer):
                raise ContractError(
                    f"views.lifecycles cannot show {name!r} beside {fact!r}: name a fact that a step changes, not the "
                    "one being followed or the answer, which each step already shows"
                )
    return Views(dict(facts), {name: tuple(shown) for name, shown in lifecycles.items()}, answer)


def load_contract(manifest: Path) -> Contract:
    """Read and validate a manifest. Every referenced file must exist."""
    manifest = manifest.resolve()
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ContractError(f"manifest not found: {manifest}") from None
    except json.JSONDecodeError as error:
        raise ContractError(f"manifest is not JSON: {manifest}: {error}") from None
    if not isinstance(data, dict):
        raise ContractError(f"manifest must be a JSON object: {manifest}")
    missing = _REQUIRED - set(data)
    if missing:
        raise ContractError(f"manifest {manifest} lacks {sorted(missing)}")
    unknown = set(data) - _REQUIRED - _OPTIONAL
    if unknown:
        raise ContractError(f"manifest {manifest} has unknown fields {sorted(unknown)}")
    if data["version"] != 1:
        raise ContractError(f"unsupported manifest version {data['version']!r}; this plugin reads version 1")

    root = (manifest.parent / data.get("root", ".")).resolve()

    def path(value: str, what: str) -> Path:
        resolved = (manifest.parent / value).resolve()
        if not resolved.is_file():
            raise ContractError(f"{what} not found: {resolved}")
        return resolved

    actions = data["actions"]
    if not isinstance(actions, dict) or not actions or not all(isinstance(key, str) for key in actions):
        raise ContractError("manifest field 'actions' must map each action name to its implementation boundary")
    raw_bounds = data["bounds"]
    if not isinstance(raw_bounds, dict):
        raise ContractError("manifest field 'bounds' must be an object")
    unknown_bounds = set(raw_bounds) - {"seed", "max_samples", "max_steps", "n_traces"}
    if unknown_bounds:
        raise ContractError(f"unknown bounds {sorted(unknown_bounds)}")
    bounds = Bounds(
        seed=_positive(raw_bounds, "seed", minimum=0),
        max_samples=_positive(raw_bounds, "max_samples"),
        max_steps=_positive(raw_bounds, "max_steps"),
        n_traces=_positive(raw_bounds, "n_traces", minimum=0),
    )
    witnesses = _names(data, "witnesses")
    mutants = _mutants(data)
    if not witnesses and bounds.n_traces == 0:
        raise ContractError("a contract needs at least one witness or one sampled trace")

    convention = data.get("convention", "event")
    if convention not in ("event", "mbt"):
        raise ContractError("convention must be 'event' or 'mbt'")
    mbt = data.get("mbt", True)
    if not isinstance(mbt, bool):
        raise ContractError("mbt must be true or false")
    if convention == "mbt":
        if witnesses:
            raise ContractError(
                "the mbt convention cannot drive named witnesses: `quint test --out-itf` emits no "
                "mbt::actionTaken metadata (Quint 0.35.0). Use the event convention for witnesses."
            )
        if not mbt:
            raise ContractError("the mbt convention requires mbt: true")

    observe = data.get("observe", "observed")
    if isinstance(observe, str) and observe:
        observed, single = (observe,), True
    elif isinstance(observe, list) and observe and all(isinstance(item, str) and item for item in observe):
        observed, single = tuple(observe), False
    else:
        raise ContractError("observe must be a state variable name or a non-empty list of names")

    historical = data.get("historical")
    historical_sha256 = data.get("historical_sha256")
    if (historical is None) != (historical_sha256 is None):
        raise ContractError("historical and historical_sha256 must be given together")
    sources = data.get("sources", [])
    if not isinstance(sources, list) or not all(isinstance(item, str) for item in sources):
        raise ContractError("sources must be a list of paths")
    attest = data.get("attest")
    attestation = None
    if attest is not None:
        if not isinstance(attest, dict) or set(attest) != {"package", "source"}:
            raise ContractError("attest must be {'package': name, 'source': directory}")
        source_dir = (root / _string(attest, "source")).resolve()
        if not source_dir.is_dir():
            raise ContractError(f"attest.source is not a directory: {source_dir}")
        attestation = Attestation(_string(attest, "package"), source_dir)
    limits = data.get("limits", [])
    if isinstance(limits, str):
        limits = [limits]

    contract = Contract(
        name=_string(data, "name", manifest.parent.name),
        manifest=manifest,
        root=root,
        module=_string(data, "module"),
        model=path(_string(data, "model"), "model"),
        invariant=_string(data, "invariant"),
        actions=dict(actions),
        bounds=bounds,
        witnesses=witnesses,
        mutant_specs=mutants,
        bugs_found=_bugs(data, tuple(mutant.name for mutant in mutants)),
        convention=convention,
        event=_string(data, "event", "event"),
        action_field=_string(data, "action_field", "op"),
        observe=observed,
        observe_single=single,
        mbt=mbt,
        init=_string(data, "init", "init"),
        step=_string(data, "step", "step"),
        backend=_string(data, "backend", "typescript"),
        quint_version=_string(data, "quint_version", DEFAULT_QUINT_VERSION),
        historical=path(historical, "historical model") if historical else None,
        historical_sha256=historical_sha256,
        sources=tuple((root / item).resolve() for item in sources) if sources else (),
        attest=attestation,
        limits=tuple(str(item) for item in limits),
        codegen_header=path(_string(data, "codegen_header"), "codegen_header") if "codegen_header" in data else None,
        invariant_meaning=_string(data, "invariant_meaning") if "invariant_meaning" in data else None,
        description=_string(data, "description") if data.get("description") else None,
        questions=_questions(data.get("questions", {}), witnesses),
        views=_views(data["views"]) if "views" in data else None,
    )
    check_sources(contract)
    return contract


def check_sources(contract: Contract) -> None:
    for source in contract.sources:
        if not source.is_file():
            raise ContractError(f"manifest source missing: {source}")
