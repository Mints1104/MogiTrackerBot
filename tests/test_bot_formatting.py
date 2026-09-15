from __future__ import annotations

from bot import (
    ENTRY_PATTERN,
    HELP_COMMANDS,
    build_help_embeds,
    chunk_help_commands,
    current_month_key,
    format_month_label,
    format_mogi_reset_confirmation,
    format_mogi_stats_lines_plaintext,
    format_mogi_stats_lines,
    format_track_stats_lines_plaintext,
    format_track_stats_lines,
    paginate_codeblock_lines,
    paginate_lines,
    resolve_default_month_index,
)
from mogi_tracker.database import (
    MogiStatsRow,
    ResetUserDataResult,
    TrackStatsRow,
)


def test_entry_pattern_accepts_track_abbreviations_ending_in_digits() -> None:
    match = ENTRY_PATTERN.match("rVL1 3")

    assert match is not None
    assert match.groups() == ("rVL1", "3")


def test_entry_pattern_accepts_full_track_names_ending_in_digits() -> None:
    match = ENTRY_PATTERN.match("Mario Circuit 1 12")

    assert match is not None
    assert match.groups() == ("Mario Circuit 1", "12")


def test_paginate_lines_splits_when_over_limit() -> None:
    lines = ["A" * 30, "B" * 30, "C" * 30]
    pages = paginate_lines("Title", lines, max_chars=50)

    assert len(pages) == 3
    assert pages[0].startswith("Title\n")
    assert pages[1].startswith("Title\n")
    assert pages[2].startswith("Title\n")


def test_paginate_lines_keeps_single_page_when_short() -> None:
    lines = ["one", "two", "three"]
    pages = paginate_lines("Title", lines, max_chars=200)

    assert len(pages) == 1
    assert pages[0] == "Title\none\ntwo\nthree"


def test_format_track_stats_lines_contract() -> None:
    rows = [
        TrackStatsRow("FO", "Faraway Oasis", 3, 2.3333, 1, 4),
        TrackStatsRow("BC", "Bowser's Castle", 2, 5.0, 4, 6),
    ]
    lines = format_track_stats_lines(rows)

    assert lines[0] == "Track |   Avg | Count | Best | Worst"
    assert lines[1] == "-" * len(lines[0])
    assert lines[2] == "FO    |  2.33 |     3 |    1 |     4"
    assert lines[3] == "BC    |  5.00 |     2 |    4 |     6"


def test_format_track_stats_lines_plaintext_contract() -> None:
    rows = [
        TrackStatsRow("FO", "Faraway Oasis", 3, 2.3333, 1, 4),
        TrackStatsRow("BC", "Bowser's Castle", 2, 5.0, 4, 6),
    ]
    lines = format_track_stats_lines_plaintext(rows)

    assert lines[0] == "FO | Avg: 2.33 | Best: 1 | Worst: 4 | Races: 3"
    assert lines[1] == "BC | Avg: 5.00 | Best: 4 | Worst: 6 | Races: 2"


def test_format_month_label_renders_full_month_name() -> None:
    assert format_month_label("2026-04") == "April 2026"


def test_resolve_default_month_index_prefers_current_month_when_present() -> None:
    months = ["2026-02", "2026-03", "2026-04"]

    assert resolve_default_month_index(months, "2026-03") == 1


def test_resolve_default_month_index_falls_back_to_latest_month() -> None:
    months = ["2026-02", "2026-03"]

    assert resolve_default_month_index(months, "2026-06") == 1


def test_current_month_key_matches_utc_year_month_format() -> None:
    assert len(current_month_key()) == 7
    assert current_month_key()[4] == "-"


def test_paginate_codeblock_lines_wraps_in_codeblock() -> None:
    lines = ["Track | Avg", "FO    | 2.33"]
    pages = paginate_codeblock_lines("Track Stats (12p)", lines)

    assert pages[0].startswith("Track Stats (12p)\n```text\n")
    assert pages[0].endswith("\n```")


def test_format_mogi_stats_lines_contract() -> None:
    rows = [
        MogiStatsRow(12, 12, 3.5, 1, 8, "2026-03-23T10:00:00+00:00", "2026-03-23T10:30:00+00:00"),
    ]
    lines = format_mogi_stats_lines(rows)

    assert lines[0] == "Mogi |   Avg | Best | Worst"
    assert lines[1] == "-" * len(lines[0])
    assert lines[2] == "  12 |  3.50 |    1 |     8"


def test_format_mogi_stats_lines_plaintext_contract() -> None:
    rows = [
        MogiStatsRow(12, 12, 3.5, 1, 8, "2026-03-23T10:00:00+00:00", "2026-03-23T10:30:00+00:00"),
    ]
    lines = format_mogi_stats_lines_plaintext(rows)

    assert lines[0] == "#12 | Avg: 3.50 | Best: 1 | Worst: 8"


def test_format_mogi_reset_confirmation_pluralizes_counts() -> None:
    plural = format_mogi_reset_confirmation(ResetUserDataResult(mogis_deleted=3, races_deleted=20))
    singular = format_mogi_reset_confirmation(ResetUserDataResult(mogis_deleted=1, races_deleted=1))

    assert plural == "Your mogi data has been reset.\nDeleted 3 mogis and 20 races."
    assert singular == "Your mogi data has been reset.\nDeleted 1 mogi and 1 race."


def test_paginate_lines_supports_gamemode_title_labels() -> None:
    lines = ["Mogi | Avg", "1    | 3.25"]
    pages = paginate_codeblock_lines("Mogi Stats (24p)", lines)

    assert pages[0].startswith("Mogi Stats (24p)\n```text\n")


def test_chunk_help_commands_splits_expected_sizes() -> None:
    chunks = chunk_help_commands(HELP_COMMANDS, page_size=4)

    assert len(chunks) >= 2
    assert len(chunks[0]) == 4
    assert sum(len(chunk) for chunk in chunks) == len(HELP_COMMANDS)


def test_build_help_embeds_contains_multiple_pages() -> None:
    embeds = build_help_embeds()

    assert len(embeds) >= 2
    assert embeds[0].title == "Mogi Tracker Help"
    assert any(field.name == "mogi_start" for field in embeds[0].fields)
