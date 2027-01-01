"""Прослойка Stem Fission понимает ту же команду, что demucs, и кладёт файлы туда, где их ищет код."""
from pathlib import Path

from tools import stem_fission_cli as cli


def test_same_command_and_layout_as_demucs():
    args = cli.parse(["-n", "htdemucs", "--two-stems", "vocals", "-j", "1", "-o", "work/sep", "work/mix44.wav"])
    voice, rest = cli.targets(args, args.files[0])
    assert voice == Path("work/sep/htdemucs/mix44/vocals.wav")
    assert rest == Path("work/sep/htdemucs/mix44/no_vocals.wav")
