"""The library model replayed against its own expectations: these tests are about what reports show of a model."""

import pytest

from pytest_quint_connect import quint_contract
from pytest_quint_connect.itf import load_trace
from pytest_quint_connect.replay import steps


class Echo:
    def __init__(self, case) -> None:
        self.expected = (expected for _, expected in steps(load_trace(case.trace), case.contract))

    def step(self, step) -> None:
        self.current = next(self.expected)

    def observe(self) -> object:
        return self.current


@pytest.fixture
def echo():
    return Echo


test_library = quint_contract("quint-connect.json", driver="echo")
