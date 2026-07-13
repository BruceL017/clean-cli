import subprocess

from cleanapp import providers


def test_uv_ignores_executable_detail_lines(monkeypatch) -> None:
    output = "nano-pdf v0.2.1\n- nano-pdf\ntavily-cli v0.1.1\n- tvly\n"
    monkeypatch.setattr(providers, "_run", lambda *_: subprocess.CompletedProcess([], 0, output, ""))
    assert [item.name for item in providers.uv()] == ["nano-pdf", "tavily-cli"]
