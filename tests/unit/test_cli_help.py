from tests.cli_help import visible_help


def test_visible_help_strips_only_terminal_styles() -> None:
    assert visible_help("\x1b[1;2m-\x1b[0m-json\n") == "--json\n"
    assert visible_help("-json\n--runs") == "-json\n--runs"
    assert visible_help("-\x1b[2K-json") != "--json"
