"""Comprehensive tests for ANSI escape sequence stripping (ECMA-48).

The strip_ansi function in tools/ansi_strip.py is the source-level fix for
ANSI codes leaking into the model's context via terminal/execute_code output.
It must strip ALL terminal escape sequences while preserving legitimate text.
"""

from tools.ansi_strip import (
    strip_ansi,
    strip_tqdm,
    strip_cr,
    apply_output_filters,
    DEFAULT_OUTPUT_FILTERS,
)


class TestStripAnsiBasicSGR:
    """Select Graphic Rendition — the most common ANSI sequences."""

    def test_reset(self):
        assert strip_ansi("\x1b[0m") == ""

    def test_color(self):
        assert strip_ansi("\x1b[31;1m") == ""

    def test_truecolor_semicolon(self):
        assert strip_ansi("\x1b[38;2;255;0;0m") == ""

    def test_truecolor_colon_separated(self):
        """Modern terminals use colon-separated SGR params."""
        assert strip_ansi("\x1b[38:2:255:0:0m") == ""
        assert strip_ansi("\x1b[48:2:0:255:0m") == ""


class TestStripAnsiCSIPrivateMode:
    """CSI sequences with ? prefix (DEC private modes)."""

    def test_cursor_show_hide(self):
        assert strip_ansi("\x1b[?25h") == ""
        assert strip_ansi("\x1b[?25l") == ""

    def test_alt_screen(self):
        assert strip_ansi("\x1b[?1049h") == ""
        assert strip_ansi("\x1b[?1049l") == ""

    def test_bracketed_paste(self):
        assert strip_ansi("\x1b[?2004h") == ""


class TestStripAnsiCSIIntermediate:
    """CSI sequences with intermediate bytes (space, etc.)."""

    def test_cursor_shape(self):
        assert strip_ansi("\x1b[0 q") == ""
        assert strip_ansi("\x1b[2 q") == ""
        assert strip_ansi("\x1b[6 q") == ""


class TestStripAnsiOSC:
    """Operating System Command sequences."""

    def test_bel_terminator(self):
        assert strip_ansi("\x1b]0;title\x07") == ""

    def test_st_terminator(self):
        assert strip_ansi("\x1b]0;title\x1b\\") == ""

    def test_hyperlink_preserves_text(self):
        assert strip_ansi(
            "\x1b]8;;https://example.com\x1b\\click\x1b]8;;\x1b\\"
        ) == "click"


class TestStripAnsiDECPrivate:
    """DEC private / Fp escape sequences."""

    def test_save_restore_cursor(self):
        assert strip_ansi("\x1b7") == ""
        assert strip_ansi("\x1b8") == ""

    def test_keypad_modes(self):
        assert strip_ansi("\x1b=") == ""
        assert strip_ansi("\x1b>") == ""


class TestStripAnsiFe:
    """Fe (C1 as 7-bit) escape sequences."""

    def test_reverse_index(self):
        assert strip_ansi("\x1bM") == ""

    def test_reset_terminal(self):
        assert strip_ansi("\x1bc") == ""

    def test_index_and_newline(self):
        assert strip_ansi("\x1bD") == ""
        assert strip_ansi("\x1bE") == ""


class TestStripAnsiNF:
    """nF (character set selection) sequences."""

    def test_charset_selection(self):
        assert strip_ansi("\x1b(A") == ""
        assert strip_ansi("\x1b(B") == ""
        assert strip_ansi("\x1b(0") == ""


class TestStripAnsiDCS:
    """Device Control String sequences."""

    def test_dcs(self):
        assert strip_ansi("\x1bP+q\x1b\\") == ""


class TestStripAnsi8BitC1:
    """8-bit C1 control characters."""

    def test_8bit_csi(self):
        assert strip_ansi("\x9b31m") == ""
        assert strip_ansi("\x9b38;2;255;0;0m") == ""

    def test_8bit_standalone(self):
        assert strip_ansi("\x9c") == ""
        assert strip_ansi("\x9d") == ""
        assert strip_ansi("\x90") == ""


class TestStripAnsiRealWorld:
    """Real-world contamination scenarios from bug reports."""

    def test_colored_shebang(self):
        """The original reported bug: shebang corrupted by color codes."""
        assert strip_ansi(
            "\x1b[32m#!/usr/bin/env python3\x1b[0m\nprint('hello')"
        ) == "#!/usr/bin/env python3\nprint('hello')"

    def test_stacked_sgr(self):
        assert strip_ansi(
            "\x1b[1m\x1b[31m\x1b[42mhello\x1b[0m"
        ) == "hello"

    def test_ansi_mid_code(self):
        assert strip_ansi(
            "def foo(\x1b[33m):\x1b[0m\n    return 42"
        ) == "def foo():\n    return 42"


class TestStripAnsiPassthrough:
    """Clean content must pass through unmodified."""

    def test_plain_text(self):
        assert strip_ansi("normal text") == "normal text"

    def test_empty(self):
        assert strip_ansi("") == ""

    def test_none(self):
        assert strip_ansi(None) is None

    def test_whitespace_preserved(self):
        assert strip_ansi("line1\nline2\ttab") == "line1\nline2\ttab"

    def test_unicode_safe(self):
        assert strip_ansi("emoji 🎉 and ñ café") == "emoji 🎉 and ñ café"

    def test_backslash_in_code(self):
        code = "path = 'C:\\\\Users\\\\test'"
        assert strip_ansi(code) == code

    def test_square_brackets_in_code(self):
        """Array indexing must not be confused with CSI."""
        code = "arr[0] = arr[31]"
        assert strip_ansi(code) == code


class TestStripTqdm:
    """Tests for strip_tqdm - removing tqdm-style progress bar lines."""

    def test_passthrough_no_cr(self):
        """Text without carriage returns should pass through unchanged."""
        assert strip_tqdm("normal text\nline2") == "normal text\nline2"

    def test_passthrough_empty(self):
        """Empty text should pass through unchanged."""
        assert strip_tqdm("") == ""
        assert strip_tqdm(None) is None

    def test_single_tqdm_line(self):
        """Single progress line should be preserved."""
        assert strip_tqdm("100%|██████████| 10/10 [00:10<00:00]\r") == "100%|██████████| 10/10 [00:10<00:00]"

    def test_multiple_tqdm_updates(self):
        """Intermediate progress updates should be removed, keeping only the last."""
        progress = "10%|█         | 1/10 [00:01<00:09]\r20%|██        | 2/10 [00:02<00:08]\r100%|██████████| 10/10 [00:10<00:00]\r"
        assert strip_tqdm(progress) == "100%|██████████| 10/10 [00:10<00:00]"

    def test_tqdm_with_newline(self):
        """Progress followed by \r\n should strip \r and keep \n."""
        assert strip_tqdm("100%|██████████| 10/10 [00:10<00:00]\r\nDone") == "100%|██████████| 10/10 [00:10<00:00]\nDone"

    def test_tqdm_with_content_before(self):
        """Content before progress updates should be preserved."""
        text = "Starting...\n10%|█         | 1/10 [00:01<00:09]\r50%|█████     | 5/10 [00:05<00:05]\r100%|██████████| 10/10 [00:10<00:00]\r\nComplete!"
        assert strip_tqdm(text) == "Starting...\n100%|██████████| 10/10 [00:10<00:00]\nComplete!"


class TestStripCr:
    """Tests for strip_cr - keeping only the final segment after each \\r."""

    def test_passthrough_no_cr(self):
        """Text without carriage returns should pass through unchanged."""
        assert strip_cr("normal text\nline2") == "normal text\nline2"

    def test_passthrough_empty(self):
        """Empty text should pass through unchanged."""
        assert strip_cr("") == ""
        assert strip_cr(None) is None

    def test_single_line_cr_overwrite(self):
        """Inline \\r should keep only the final segment."""
        assert strip_cr("first\rsecond\rthird") == "third"

    def test_multiple_lines_with_cr(self):
        """Each line is processed independently."""
        text = "line1\noverwrite1\roverwrite2\nline3\na\rb\rc"
        assert strip_cr(text) == "line1\noverwrite2\nline3\nc"

    def test_cr_at_end(self):
        """\\r at end of line should result in empty string for that line."""
        assert strip_cr("text\r") == ""


class TestApplyOutputFilters:
    """Tests for apply_output_filters - applying multiple filters in sequence."""

    def test_empty_filters(self):
        """Empty filter list should return text unchanged."""
        assert apply_output_filters("normal text", []) == "normal text"

    def test_empty_text(self):
        """Empty text should pass through."""
        assert apply_output_filters("", ["ansi"]) == ""
        assert apply_output_filters(None, ["ansi"]) is None

    def test_ansi_filter(self):
        """ANSI filter should strip escape sequences."""
        assert apply_output_filters("\x1b[31mred text\x1b[0m", ["ansi"]) == "red text"

    def test_tqdm_filter(self):
        """tqdm filter should remove intermediate progress updates."""
        progress = "10%\r50%\r100%\r\nDone"
        assert apply_output_filters(progress, ["tqdm"]) == "100%\nDone"

    def test_carriage_return_filter(self):
        """carriage_return filter should keep only final segments."""
        assert apply_output_filters("first\rsecond\rthird", ["carriage_return"]) == "third"

    def test_filters_applied_in_order(self):
        """Filters should be applied in the order specified."""
        text = "\x1b[32m10%\x1b[0m\r\x1b[33m50%\x1b[0m\r\x1b[32m100%\x1b[0m\r\nDone"
        filtered = apply_output_filters(text, ["ansi", "tqdm"])
        assert filtered == "100%\nDone"

    def test_default_filters_constant(self):
        """DEFAULT_OUTPUT_FILTERS should have the expected value."""
        assert DEFAULT_OUTPUT_FILTERS == ["ansi", "tqdm", "carriage_return"]

    def test_unknown_filter_ignored(self):
        """Unknown filter names should be ignored."""
        assert apply_output_filters("text", ["unknown_filter"]) == "text"

    def test_complex_scenario(self):
        """Complex real-world scenario combining all filters."""
        output = (
            "Starting process...\n"
            "\x1b[32m  0%|\x1b[0m          | 0/10 [00:00<?]\r"
            "\x1b[32m 50%|\x1b[0m█████     | 5/10 [00:05<00:05]\r"
            "\x1b[32m100%|\x1b[0m██████████| 10/10 [00:10<00:00]\r\n"
            "Process overwritten\rProcess completed\n"
            "Final line"
        )
        filtered = apply_output_filters(output, DEFAULT_OUTPUT_FILTERS)
        assert "100%|██████████| 10/10 [00:10<00:00]" in filtered
        assert "\x1b" not in filtered
        assert "Process overwritten" not in filtered
        assert "Process completed" in filtered
