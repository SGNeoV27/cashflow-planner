"""The desktop launcher's self-test, which the Windows build also runs."""

from webapp import desktop


def test_check_mode_serves_app_and_reports(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CASHFLOW_DB", str(tmp_path / "clients.db"))
    monkeypatch.setattr(desktop, "HOME", tmp_path)
    assert desktop.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "CHECK PASSED" in out
    assert "sample PDF report" in out
    assert (tmp_path / "logs").is_dir()
