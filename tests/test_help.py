"""--help is often read through `head -30`, so what a caller must get right has to come before that cut."""
import re

import pytest

COMMANDS = ["search", "read", "image", "text", "doctor"]


@pytest.mark.parametrize("command", COMMANDS)
def test_every_argument_is_explained_in_the_first_30_lines(cli, command):
    lines = cli(command, "--help").out.splitlines()
    usage = lines[0]
    expected = set(re.findall(r"--[a-z][a-z-]*", usage)) | set(re.findall(r"\b(?:QUERY|PATH|FILE)\b", usage))
    explained = {match for line in lines[1:30] if re.match(r"  \S", line) for match in re.findall(r"^  (?:-\w[^,]*, )?(--[a-z][a-z-]*|[A-Z]+)", line)}
    assert expected and expected <= explained, expected - explained


@pytest.mark.parametrize(
    "command, words",
    [
        ("search", ["check coverage", "hidden"]),  # what 0 hits does not say
        ("read", ["No warning", "not checked"]),  # what an empty warning list does not say
        ("image", ["drawn", "extracted"]),
        ("text", ["path<TAB>unit<TAB>text"]),
    ],
)
def test_how_to_take_the_result_comes_before_the_arguments(cli, command, words):
    text = cli(command, "--help").out
    about = text[: text.index("\npositional arguments:")]
    assert all(word in about for word in words), about
