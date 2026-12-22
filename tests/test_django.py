"""History isolation on a real Django project: pytest-django's ``db``, SQLite and real Quint histories.

The contract is a table of notes where adding a name twice keeps one row. Its driver does nothing in
``init``: like most database-backed drivers, it relies on each history starting from an empty table.
Sessions run in a subprocess because Django can be configured only once per process.
"""

import json
from pathlib import Path

import pytest

MODEL = """
module notes {
  type Event = { op: str, name: str }
  var event: Event
  var names: Set[str]            // model-only: which names exist
  var observed: { rows: int }

  action init = all { event' = { op: "init", name: "" }, names' = Set(), observed' = { rows: 0 } }

  action add(name: str): bool = {
    val after = names.union(Set(name))
    all { event' = { op: "add", name: name }, names' = after, observed' = { rows: after.size() } }
  }

  action step = { nondet name = Set("a", "b", "c", "d").oneOf() add(name) }

  val bounded = observed.rows <= 4
}
"""

MANIFEST = {
    "version": 1,
    "name": "notes",
    "module": "notes",
    "model": "notes.qnt",
    "invariant": "bounded",
    "actions": {"init": "an empty table", "add": "Note.objects.get_or_create(name=...)"},
    "witnesses": [],
    "mutants": [
        {"name": "always-inserts", "description": "adding a name twice stores two rows"},
        {"name": "harmless", "description": "behaves exactly like the real code, so no history may catch it"},
    ],
    "bounds": {"seed": 7, "max_samples": 50, "max_steps": 2, "n_traces": 8},
}

CONFTEST = """
from contextlib import contextmanager

import pytest
from django.core.management import call_command
from django.db import transaction
from notes.models import Note

from pytest_quint_connect.django import rolled_back


class Driver:
    def __init__(self, mutant):
        self.mutant = mutant

    def step(self, step):
        if step.action == "init":
            return
        if self.mutant == "always-inserts":
            Note.objects.create(name=step.args["name"])
        else:
            with transaction.atomic(durable=True):
                Note.objects.get_or_create(name=step.args["name"])

    def observe(self):
        return {"rows": Note.objects.count()}


@pytest.fixture
def notes_driver(db):
    return lambda context: Driver(context.mutant)


@pytest.fixture
def rollback(db):
    return rolled_back


@pytest.fixture
def flushed(transactional_db):
    # As docs/drivers.md gives it, for code that needs real commits.
    @contextmanager
    def isolation():
        try:
            yield
        finally:
            call_command("flush", interactive=False, verbosity=0)

    return isolation
"""


@pytest.fixture
def project(pytester: pytest.Pytester) -> Path:
    database = '{"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}'
    pytester.makepyfile(
        settings=f"""
        SECRET_KEY = "test"
        INSTALLED_APPS = ["notes"]
        DATABASES = {{"default": {database}, "other": {database}}}
        DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
        """
    )
    app = pytester.mkpydir("notes")
    (app / "models.py").write_text(
        "from django.db import models\n\n\nclass Note(models.Model):\n    name = models.TextField()\n", encoding="utf-8"
    )
    (pytester.path / "notes.qnt").write_text(MODEL, encoding="utf-8")
    (pytester.path / "quint-connect.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    pytester.makeini("[pytest]\npythonpath = .\nDJANGO_SETTINGS_MODULE = settings\n")
    pytester.makeconftest(CONFTEST)
    return pytester.path


def declare(pytester: pytest.Pytester, isolation: str) -> None:
    pytester.makepyfile(
        test_notes="from pytest_quint_connect import quint_contract\n\n"
        f'test_notes = quint_contract("quint-connect.json", driver="notes_driver"{isolation})\n'
    )


def evidence(root: Path) -> dict:
    receipt = json.loads((root / ".artifacts/quint-connect/results.json").read_text(encoding="utf-8"))
    return receipt["contracts"][0]


@pytest.mark.parametrize("isolation", ["rollback", "flushed"])
def test_isolation_keeps_rows_from_leaking_into_the_next_mutant_history(
    pytester: pytest.Pytester, project: Path, isolation: str
) -> None:
    # Without isolation, `db` rolls back once per test, so one mutant's histories share a table: the second
    # history finds the first one's rows, and a mutant that breaks nothing looks caught.
    declare(pytester, "")
    pytester.runpytest_subprocess().assert_outcomes(passed=11)
    leaky = evidence(project)["tests"][0]["mutations"]
    assert leaky["harmless"]["detected_by"] == "sample-1" and leaky["harmless"]["state"] == 0
    assert leaky["harmless"]["samples_diverged"] == 7
    # Isolated, the harmless mutant survives, as it must, and the real one is caught only where a name repeats.
    declare(pytester, f', isolation="{isolation}"')
    isolated = pytester.runpytest_subprocess()
    isolated.assert_outcomes(passed=10, failed=1)
    contract = evidence(project)
    (test,) = contract["tests"]
    assert {case: finding["survived"] for case, finding in test["findings"].items()} == {"mutant-harmless": 8}
    repeats = 0
    for trace in contract["traces"].values():
        added = [state["event"]["name"] for state in json.loads(Path(trace).read_text())["states"][1:]]
        repeats += len(set(added)) < len(added)
    assert 0 < repeats < 8
    assert test["mutations"]["always-inserts"]["samples_diverged"] == repeats
    assert test["mutations"]["always-inserts"]["state"] > 0


def test_a_contract_that_uses_db_never_touches_the_configured_database(
    pytester: pytest.Pytester, project: Path
) -> None:
    # pytest-django creates test databases only for the tests whose declared fixtures reach `db`. A driver
    # fixture requested only while the test runs left the contract on the database named in the settings.
    settings = project / "settings.py"
    settings.write_text(settings.read_text().replace(":memory:", "configured.sqlite3", 1), encoding="utf-8")
    declare(pytester, "")
    pytester.runpytest_subprocess("-k", "sample").assert_outcomes(passed=8, deselected=3)
    assert not (project / "configured.sqlite3").exists()


def test_rolled_back_undoes_every_named_database_and_runs_no_commit_callback(
    pytester: pytest.Pytester, project: Path
) -> None:
    pytester.makepyfile(
        test_rolled_back="""
        import pytest
        from django.db import transaction
        from notes.models import Note

        from pytest_quint_connect.django import rolled_back


        def rows():
            return [Note.objects.using(alias).count() for alias in ("default", "other")]


        def add(called):
            for alias in ("default", "other"):
                Note.objects.using(alias).create(name="a")
                transaction.on_commit(lambda: called.append(alias), using=alias)


        @pytest.mark.parametrize("transactional", [False, True])
        def test_undone(request, transactional):
            # Inside pytest-django's own transaction it is a savepoint; without one, a transaction.
            request.node.add_marker(
                pytest.mark.django_db(databases=["default", "other"], transaction=transactional)
            )
            request.getfixturevalue("transactional_db" if transactional else "db")
            called = []
            Note.objects.create(name="kept")
            with rolled_back("default", "other"):
                add(called)
                assert rows() == [2, 1]
            assert rows() == [1, 0]
            with pytest.raises(RuntimeError, match="original"), rolled_back("default", "other"):
                add(called)
                raise RuntimeError("original")
            assert rows() == [1, 0] and called == []
            # Only "default" when no database is named.
            with rolled_back():
                add(called)
            assert rows() == [1, 1]
        """
    )
    result = pytester.runpytest_subprocess("test_rolled_back.py")
    result.assert_outcomes(passed=2)


def test_the_plugin_never_imports_django(pytester: pytest.Pytester) -> None:
    script = (
        "import sys, pytest_quint_connect.plugin, pytest_quint_connect.django\n"
        "assert not [name for name in sys.modules if name.partition('.')[0] == 'django']\n"
    )
    assert pytester.runpython_c(script).ret == 0
