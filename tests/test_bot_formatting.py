from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from bot import (
    ENTRY_PATTERN,
    HELP_COMMANDS,
    build_help_embeds,
    build_profile_embed,
    build_mogi_stats_embeds,
    chunk_items,
    current_month_key,
    discord_date,
    format_mogi_and_race_counts,
    format_mogi_stopped_message,
    format_status,
    format_trend,
    format_month_label,
    format_mogi_history_summary,
    format_delete_all_confirmation,
    format_mogi_stats_lines,
    format_track_history_summary,
    format_track_stats_lines,
    guild_or_dm,
    match_course_choices,
    plural,
    resolve_default_month_index,
)
from mogi_tracker.database import (
    MogiStatsRow,
    ResetUserDataResult,
    TrackHistoryPoint,
    TrackStatsRow,
)


def make_mogi_row(mogi_id: int) -> MogiStatsRow:
    return MogiStatsRow(mogi_id, 12, 5.0, 1, 9, "2026-03-23T10:00:00+00:00", None, 96)


def make_history(placements: list[int]) -> list[TrackHistoryPoint]:
    return [
        TrackHistoryPoint(
            mogi_id=index + 1,
            race_number=1,
            placement=placement,
            played_at=f"2026-03-{index + 1:02d}T10:00:00+00:00",
        )
        for index, placement in enumerate(placements)
    ]


def test_entry_pattern_accepts_track_abbreviations_ending_in_digits() -> None:
    match = ENTRY_PATTERN.match("rVL1 3")

    assert match is not None
    assert match.groups() == ("rVL1", "3")


def test_entry_pattern_accepts_full_track_names_ending_in_digits() -> None:
    match = ENTRY_PATTERN.match("Mario Circuit 1 12")

    assert match is not None
    assert match.groups() == ("Mario Circuit 1", "12")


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


def test_format_mogi_stats_lines_contract() -> None:
    rows = [
        MogiStatsRow(12, 12, 3.5, 1, 8, "2026-03-23T10:00:00+00:00", "2026-03-23T10:30:00+00:00", 120),
    ]
    lines = format_mogi_stats_lines(rows)

    assert lines[0] == "Mogi |   Avg | Best | Worst | Pts"
    assert lines[1] == "-" * len(lines[0])
    assert lines[2] == "  12 |  3.50 |    1 |     8 | 120"


def test_build_mogi_stats_embeds_splits_into_pages_of_30_oldest_first() -> None:
    rows = [make_mogi_row(mogi_id) for mogi_id in range(1, 66)]

    embeds = build_mogi_stats_embeds(rows, 12)

    assert len(embeds) == 3
    assert embeds[0].footer.text == "Mogis 1–30 of 65 (oldest → newest)"
    assert embeds[-1].footer.text == "Mogis 61–65 of 65 (oldest → newest)"
    assert embeds[-1].description.startswith("```text\n")
    assert "  65 |" in embeds[-1].description
    assert "  30 |" not in embeds[-1].description


def test_format_track_history_summary_reports_recent_trend() -> None:
    placements = [8] * 10 + [2] * 10

    summary = format_track_history_summary(make_history(placements))

    assert summary.splitlines() == [
        "Races: 20",
        "Average: 5.00",
        "Best: 2nd · Worst: 8th",
        "Last 10 average: 2.00 (3.00 better than overall)",
        "Played: 2026-03-01 → 2026-03-20",
    ]


def test_format_track_history_summary_skips_trend_with_few_races() -> None:
    summary = format_track_history_summary(make_history([3, 5]))

    assert "Last 10" not in summary
    assert summary.splitlines()[0] == "Races: 2"


def test_match_course_choices_filters_by_abbreviation() -> None:
    assert [abbr for abbr, _ in match_course_choices("gv")] == ["rGV1", "rGV2", "rGV3"]


def test_match_course_choices_ranks_prefix_matches_first() -> None:
    abbrs = [abbr for abbr, _ in match_course_choices("b")]

    assert abbrs[:2] == ["BC", "BCi"]


def test_match_course_choices_lists_routes_for_a_plain_track_name() -> None:
    abbrs = [abbr for abbr, _ in match_course_choices("rKTB")]

    assert abbrs[0] == "rKTB"
    assert "WS→rKTB" in abbrs


def test_match_course_choices_caps_empty_query_at_discord_limit() -> None:
    assert len(match_course_choices("")) == 25


def test_match_course_choices_shows_full_route_names() -> None:
    choices = dict(match_course_choices("WS→"))

    assert choices["WS→rKTB"] == "Whistlestop Summit → Koopa Troopa Beach"


def test_match_course_choices_matches_route_shaped_queries() -> None:
    assert [abbr for abbr, _ in match_course_choices("WS -> KTB")] == ["WS→rKTB"]
    assert [abbr for abbr, _ in match_course_choices("whistlestop to koopa")] == ["WS→rKTB"]


def test_match_course_choices_ranks_routes_whose_start_prefix_matches_first() -> None:
    abbrs = [abbr for abbr, _ in match_course_choices("ws to k")]

    assert abbrs[:2] == ["WS→DKS", "WS→rKTB"]
    assert "rMMM→rDKP" in abbrs


def test_match_course_choices_lists_all_routes_from_start_when_end_is_empty() -> None:
    abbrs = [abbr for abbr, _ in match_course_choices("DKS -> ")]

    assert abbrs == ["DKS→CC", "DKS→MBC", "DKS→PS", "DKS→WS", "DKS→rDH", "DKS→rKTB"]


def test_entry_pattern_accepts_route_entries() -> None:
    assert ENTRY_PATTERN.match("WS -> KTB 3").groups() == ("WS -> KTB", "3")
    assert ENTRY_PATTERN.match("WS→rKTB 12").groups() == ("WS→rKTB", "12")
    assert ENTRY_PATTERN.match("Whistlestop Summit to Koopa Troopa Beach 7").groups() == (
        "Whistlestop Summit to Koopa Troopa Beach",
        "7",
    )


def test_entry_pattern_accepts_great_block_ruins_full_name() -> None:
    assert ENTRY_PATTERN.match("Great ? Block Ruins 4").groups() == ("Great ? Block Ruins", "4")


def test_format_track_stats_lines_uses_route_label() -> None:
    lines = format_track_stats_lines(
        [TrackStatsRow("WS→rKTB", "Whistlestop Summit → Koopa Troopa Beach", 3, 4.0, 2, 6)],
        "Route",
    )

    assert lines[0] == "Route   |   Avg | Count | Best | Worst"
    assert lines[2] == "WS→rKTB |  4.00 |     3 |    2 |     6"


def test_format_delete_all_confirmation_pluralizes_counts() -> None:
    plural = format_delete_all_confirmation(ResetUserDataResult(mogis_deleted=3, races_deleted=20))
    singular = format_delete_all_confirmation(ResetUserDataResult(mogis_deleted=1, races_deleted=1))

    assert plural == "Deleted 3 mogis and 20 races."
    assert singular == "Deleted 1 mogi and 1 race."


def test_chunk_items_splits_expected_sizes() -> None:
    chunks = chunk_items(HELP_COMMANDS, page_size=4)

    assert len(chunks) >= 2
    assert len(chunks[0]) == 4
    assert sum(len(chunk) for chunk in chunks) == len(HELP_COMMANDS)


def test_build_help_embeds_contains_multiple_pages() -> None:
    embeds = build_help_embeds()

    assert len(embeds) >= 2
    assert embeds[0].title == "Mogi Tracker Help"
    assert any(field.name == "mogi_start" for field in embeds[0].fields)


def make_scored_mogi(mogi_id: int, points: int, avg: float) -> MogiStatsRow:
    return MogiStatsRow(
        mogi_id, 12, avg, 1, 12, f"2026-03-{mogi_id:02d}T10:00:00+00:00", f"2026-03-{mogi_id:02d}T11:00:00+00:00", points
    )


def test_format_mogi_history_summary_reports_points_and_recent_trend() -> None:
    rows = [make_scored_mogi(mogi_id, 70, 7.0) for mogi_id in range(1, 11)]
    rows += [make_scored_mogi(mogi_id, 100, 4.0) for mogi_id in range(11, 21)]
    rows[4] = make_scored_mogi(5, 40, 9.5)

    summary = format_mogi_history_summary(rows)

    assert summary.splitlines() == [
        "Mogis: 20",
        "Average: 83.5 pts",
        "Best: 100 pts (#11) · Worst: 40 pts (#5)",
        "Last 10 average: 100.0 pts (16.5 better than overall)",
        "Played: 2026-03-01 → 2026-03-20",
    ]


def test_format_mogi_history_summary_skips_trend_with_few_mogis() -> None:
    summary = format_mogi_history_summary([make_scored_mogi(3, 90, 5.5)])

    assert "Last" not in summary
    assert summary.startswith("Mogis: 1\nAverage: 90.0 pts\n")


def make_track_row(abbr: str, races: int, avg: float) -> TrackStatsRow:
    return TrackStatsRow(abbr, f"{abbr} name", races, avg, 1, 12)


def test_build_profile_embed_summarises_mogis_and_ranks_tracks() -> None:
    rows = [make_scored_mogi(mogi_id, 70, 7.0) for mogi_id in range(1, 11)]
    rows += [make_scored_mogi(11, 100, 4.0), make_scored_mogi(12, 90, 5.0)]
    # Sorted best average first, as the track-stats query returns them. X1 has too few races.
    tracks = [make_track_row("X1", 1, 1.0)] + [
        make_track_row(abbr, 3, avg) for abbr, avg in zip("ABCDEFGH", range(2, 10))
    ]

    embed = build_profile_embed("Mints", 12, rows, tracks, "https://cdn.example/avatar.png")

    best_unix = int(datetime(2026, 3, 11, 10, tzinfo=timezone.utc).timestamp())
    assert embed.title == "Mints's Profile (12p)"
    assert embed.description.splitlines() == [
        "Mogis: 12 · Races: 144",
        "Average: 74.2 pts · 6.58 placement",
        f"Best mogi: 100 pts (#11, <t:{best_unix}:d>)",
        "Last 5: 70 · 70 · 70 · 100 · 90 pts (oldest → newest)",
        "Last 10 average: 75.0 pts (0.8 better than overall)",
    ]
    assert embed.thumbnail.url == "https://cdn.example/avatar.png"
    best, worst = embed.fields
    assert [line.split()[0] for line in best.value.splitlines()] == [
        "**A**", "**B**", "**C**", "**D**", "**E**"
    ]
    assert best.value.splitlines()[0] == "**A** 2.00 avg · 3 races"
    # Only the tracks not already shown as best, worst first.
    assert [line.split()[0] for line in worst.value.splitlines()] == ["**H**", "**G**", "**F**"]
    assert embed.footer.text == "Tracks need 3+ races to be ranked. Routes aren't included."


def test_build_profile_embed_with_few_mogis_and_no_ranked_tracks() -> None:
    embed = build_profile_embed("Mints", 24, [make_scored_mogi(3, 90, 5.5)], [make_track_row("FO", 2, 1.5)])

    assert embed.description.splitlines()[-1] == "Last 1: 90 pts (oldest → newest)"
    [field] = embed.fields
    assert field.name == "Tracks"
    assert field.value == "Race a track 3 times to see it ranked here."
    assert embed.thumbnail.url is None


def test_discord_date_falls_back_to_the_stored_date() -> None:
    assert discord_date("2026-03-11T10:00:00+00:00") == (
        f"<t:{int(datetime(2026, 3, 11, 10, tzinfo=timezone.utc).timestamp())}:d>"
    )
    assert discord_date("not a timestamp") == "not a time"


def test_format_status_counts_with_separators_and_singulars() -> None:
    assert format_status(1234, 12, 40) == "Tracked 1,234 mogis · 12 servers · 40 users"
    assert format_status(1, 1, 1) == "Tracked 1 mogi · 1 server · 1 user"
    assert format_status(0, 0, 0) == "Tracked 0 mogis · 0 servers · 0 users"


def test_plural_adds_s_and_thousands_separators() -> None:
    assert plural(0, "race") == "0 races"
    assert plural(1, "race") == "1 race"
    assert plural(1234, "mogi") == "1,234 mogis"
    assert format_mogi_and_race_counts(1, 2) == "1 mogi and 2 races"
    assert format_mogi_stopped_message(5, 1).startswith("**Mogi #5 stopped after 1 race.** ")
    assert format_mogi_stopped_message(5, 0).startswith("**Mogi #5 cancelled.** ")


def test_format_trend_rounds_before_choosing_the_wording() -> None:
    assert format_trend(1.5, decimals=2) == "1.50 better than overall"
    assert format_trend(-0.25, decimals=1) == "0.2 worse than overall"
    # Rounds to 0.0 at one decimal, so no "0.0 worse"; at two decimals the same gap shows.
    assert format_trend(-0.04, decimals=1) == "same as overall"
    assert format_trend(-0.04, decimals=2) == "0.04 worse than overall"
    # Too small to show at this precision, so it reads as no change rather than "0.00 better".
    assert format_trend(0.004, decimals=2) == "same as overall"


def test_guild_or_dm_uses_zero_outside_servers() -> None:
    assert guild_or_dm(SimpleNamespace(guild_id=None)) == 0
    assert guild_or_dm(SimpleNamespace(guild_id=1234)) == 1234
