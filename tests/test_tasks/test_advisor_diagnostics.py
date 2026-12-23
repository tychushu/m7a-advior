from unittest.mock import Mock

from scripts import check_advisor_runtime as diagnostic


def test_edge_only_accepts_edge():
    assert diagnostic.check_edge(lambda _: {"Browser": "Edg/123.4"})[0]
    assert not diagnostic.check_edge(lambda _: {"Browser": "Chrome/123.4"})[0]
    assert not diagnostic.check_edge(Mock(side_effect=OSError("secret")))[0]


def test_advisor_health_and_missing_path():
    session = Mock()
    factory = Mock(return_value=session)
    advisor = Mock()
    assert not diagnostic.check_advisor("", factory, advisor)[0]
    advisor.assert_not_called()
    assert diagnostic.check_advisor("/secret", factory, advisor)[0]
    session.health.assert_called_once()
    session.health.side_effect = RuntimeError("secret")
    assert diagnostic.check_advisor("/secret", factory, advisor) == (
        False, "顾问 Socket 不可用或尚未就绪")


def test_checks_are_independent(monkeypatch, capsys):
    monkeypatch.setattr(diagnostic, "check_edge", Mock(return_value=(False, "Edge 失败")))
    advisor = Mock(return_value=(True, "顾问通过"))
    monkeypatch.setattr(diagnostic, "check_advisor", advisor)
    monkeypatch.setenv("M7A_ADVISOR_SOCKET", "/secret")
    assert diagnostic.main([]) == 1
    advisor.assert_called_once()
    output = capsys.readouterr().out
    assert "Edge 失败" in output and "顾问通过" in output and "secret" not in output
