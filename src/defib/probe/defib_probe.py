"""Pytest plugin that writes each result down at once and stops tests that hang.

Results are streamed, and the last line says that all tests are done.
"""
import json
import os
import signal
import sys

import pytest

LIMIT = float(os.environ.get("DEFIB_TEST_SECONDS", "20"))
ONLY = {}  # when set: the only test functions to run, and how many seconds each may take
if os.environ.get("DEFIB_PLAN"):
    with open(os.environ["DEFIB_PLAN"]) as _f:
        ONLY = json.load(_f)["only"]

_write = os.write
_fd = os.open("/out/tests.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o666)
_timer, _alarm = signal.setitimer, signal.signal
_pid = os.getpid()


def _leave_the_patient_to_the_switches():
    """Projects with `python_files = *.py` make pytest compile the patient itself. Then no switch
    would be fitted, so here pytest is told to keep to the test files."""
    from _pytest.assertion.rewrite import AssertionRewritingHook as Hook
    switch, plain = sys.modules.get("defib_switch"), getattr(Hook, "_should_rewrite", None)
    if switch and plain:  # pytest 2 has no such method
        Hook._should_rewrite = lambda self, name, fn, state: not switch.organ(str(fn)) and plain(self, name, fn, state)


_leave_the_patient_to_the_switches()


class TooSlow(BaseException):
    """Not an Exception, so the code under test does not swallow it."""


def _late(signum, frame):
    raise TooSlow()


def _line(*row):
    _write(_fd, (json.dumps(row) + "\n").encode())


def function(nodeid):
    """tests/a.py::Case::test_x[1-2] and [3-4] are one test function."""
    return nodeid.split("[", 1)[0]


def pytest_collection_modifyitems(items):
    if ONLY:
        items[:] = [i for i in items if function(i.nodeid) in ONLY]


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item):
    switch = sys.modules.get("defib_switch")
    if switch:
        switch.current = item.nodeid
    yield
    if switch:
        switch.current = None


def _limited(item):
    _alarm(signal.SIGALRM, _late)
    _timer(signal.ITIMER_REAL, ONLY.get(function(item.nodeid), LIMIT), 1.0)  # rings again if the code ignores it
    yield
    _timer(signal.ITIMER_REAL, 0)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    yield from _limited(item)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_call(item):
    yield from _limited(item)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    yield from _limited(item)


def pytest_runtest_logreport(report):
    outcome = "xfailed" if hasattr(report, "wasxfail") else report.outcome
    _line(report.nodeid, report.when, outcome, round(report.duration, 3))


def pytest_collectreport(report):
    if report.failed:
        _line(report.nodeid, "collect", "failed", 0)


@pytest.hookimpl(tryfirst=True)
def pytest_unconfigure(config):
    """The last test is over and reported. Old software likes to hang now, waiting for threads of
    its own, so leave at once."""
    if os.getpid() != _pid or hasattr(config, "workerinput"):  # a test forked, or pytest-xdist did
        return
    _line("", "end", "", 0)
    for stream in (sys.__stdout__, sys.__stderr__):
        stream.flush()
    os._exit(0)
