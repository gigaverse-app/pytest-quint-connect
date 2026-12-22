"""History isolation for Django: undo what one history wrote to the database.

Nothing here runs unless a consumer imports it, and Django itself is imported only when a history
starts, so the plugin neither needs nor loads Django.
"""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

__all__ = ["rolled_back"]


@contextmanager
def rolled_back(*databases: str) -> Iterator[None]:
    """Run the block in a transaction on each named database (default: ``"default"``), and always roll it back.

    Return it from the fixture named by ``quint_contract(..., isolation=...)``::

        @pytest.fixture
        def rollback(db):
            return rolled_back  # or: lambda: rolled_back("default", "replica")

    Inside an open transaction, such as pytest-django's ``db``, it is a savepoint. Rolling back undoes rows and
    drops pending ``on_commit`` callbacks without running them. It does not reset sequences, caches, files or
    anything written through another connection: another thread, process or unnamed database.
    """
    with ExitStack() as stack:
        for database in databases or ("default",):
            stack.enter_context(_rolled_back(database))
        yield


@contextmanager
def _rolled_back(database: str) -> Iterator[None]:
    from django.db import transaction

    atomic = transaction.atomic(using=database)
    # What Django's own TestCase sets: code under test may open atomic(durable=True) inside a test's transaction.
    atomic._from_testcase = True
    with atomic:
        try:
            yield
        finally:
            transaction.set_rollback(True, using=database)
