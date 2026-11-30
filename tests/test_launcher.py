import socket

import launcher


def test_default_ports_avoid_the_common_8000_and_8501():
    assert launcher.DEFAULT_BACKEND_PORT not in (8000, 8501)
    assert launcher.DEFAULT_FRONTEND_PORT not in (8000, 8501)
    assert launcher.DEFAULT_BACKEND_PORT != launcher.DEFAULT_FRONTEND_PORT


def test_pick_port_keeps_a_free_preferred_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        free_port = sock.getsockname()[1]
    # Released again, so it's free now.
    assert launcher._pick_port(free_port) == free_port


def test_pick_port_falls_back_when_preferred_port_is_taken():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        taken = sock.getsockname()[1]
        picked = launcher._pick_port(taken)
        assert picked != taken
        assert launcher._port_is_free(picked)


def test_pick_port_never_returns_an_avoided_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        free_port = sock.getsockname()[1]
    assert launcher._pick_port(free_port, avoid=frozenset({free_port})) != free_port


def test_env_port_override_and_bad_value(monkeypatch):
    monkeypatch.setenv("ATP_BACKEND_PORT", "31000")
    assert launcher._env_port("ATP_BACKEND_PORT", 1) == 31000
    monkeypatch.setenv("ATP_BACKEND_PORT", "not-a-number")
    assert launcher._env_port("ATP_BACKEND_PORT", 1) == 1


def test_frontend_is_pointed_at_this_launchers_backend():
    assert launcher.BACKEND_PORT != launcher.FRONTEND_PORT
    import os

    assert os.environ["ATP_BACKEND_URL"] == f"http://127.0.0.1:{launcher.BACKEND_PORT}"
