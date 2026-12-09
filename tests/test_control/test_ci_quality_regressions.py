from control.tools import Executor


def test_close_app_reports_query_failure_without_raising(monkeypatch):
    executor = object.__new__(Executor)

    def unavailable(_command):
        raise OSError("compositor disconnected")

    monkeypatch.setattr(executor, "_query_json", unavailable)
    result = executor._tool_close_app("firefox")
    assert not result.ok
    assert "Could not close a window or tab" in result.output
