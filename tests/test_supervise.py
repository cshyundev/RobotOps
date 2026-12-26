"""Check races during cleanup of a command's remaining process group."""

import signal
from unittest.mock import Mock

import pytest

from robotops import supervise


def test_exiting_group_can_briefly_refuse_existence_probe(monkeypatch):
    child = Mock(pid=77)
    signals = Mock(side_effect=[None, PermissionError(), ProcessLookupError()])
    monkeypatch.setattr(supervise.os, "killpg", signals)
    monkeypatch.setattr(supervise.time, "sleep", lambda _: None)
    supervise.terminate_group(child)
    assert [c.args for c in signals.call_args_list] == [
        (77, signal.SIGTERM),
        (77, 0),
        (77, 0),
    ]
    child.wait.assert_called_once_with()


def test_lasting_denial_is_not_reported_as_success(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(supervise.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        supervise.time, "sleep", lambda dt: clock.__setitem__(0, clock[0] + dt)
    )

    def probe(pid, sig):
        if sig != signal.SIGTERM:
            assert sig == 0
            raise PermissionError("still denied")

    monkeypatch.setattr(supervise.os, "killpg", probe)
    with pytest.raises(PermissionError, match="still denied"):
        supervise.terminate_group(Mock(pid=77))
    assert 1.5 <= clock[0] < 1.55


def test_initial_signal_denial_is_not_retried(monkeypatch):
    blocked = Mock(side_effect=PermissionError("denied"))
    monkeypatch.setattr(supervise.os, "killpg", blocked)
    with pytest.raises(PermissionError, match="denied"):
        supervise.terminate_group(Mock(pid=77))
    blocked.assert_called_once_with(77, signal.SIGTERM)
