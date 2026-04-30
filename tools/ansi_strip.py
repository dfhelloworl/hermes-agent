"""Strip ANSI escape sequences from subprocess output.

Used by terminal_tool, code_execution_tool, and process_registry to clean
command output before returning it to the model.  This prevents ANSI codes
from entering the model's context — which is the root cause of models
copying escape sequences into file writes.

Covers the full ECMA-48 spec: CSI (including private-mode ``?`` prefix,
colon-separated params, intermediate bytes), OSC (BEL and ST terminators),
DCS/SOS/PM/APC string sequences, nF multi-byte escapes, Fp/Fe/Fs
single-byte escapes, and 8-bit C1 control characters.
"""

import re
from typing import List

_ANSI_ESCAPE_RE = re.compile(
    r"\x1b"
    r"(?:"
        r"\[[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e]"     # CSI sequence
        r"|\][\s\S]*?(?:\x07|\x1b\\)"                  # OSC (BEL or ST terminator)
        r"|[PX^_][\s\S]*?(?:\x1b\\)"                   # DCS/SOS/PM/APC strings
        r"|[\x20-\x2f]+[\x30-\x7e]"                    # nF escape sequences
        r"|[\x30-\x7e]"                                 # Fp/Fe/Fs single-byte
    r")"
    r"|\x9b[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e]"       # 8-bit CSI
    r"|\x9d[\s\S]*?(?:\x07|\x9c)"                       # 8-bit OSC
    r"|[\x80-\x9f]",                                    # Other 8-bit C1 controls
    re.DOTALL,
)

# Fast-path check — skip full regex when no escape-like bytes are present.
_HAS_ESCAPE = re.compile(r"[\x1b\x80-\x9f]")

DEFAULT_OUTPUT_FILTERS = ["ansi", "tqdm", "carriage_return"]


def strip_ansi(text: str) -> str:
    """Remove ANSI escape sequences from text.

    Returns the input unchanged (fast path) when no ESC or C1 bytes are
    present.  Safe to call on any string — clean text passes through
    with negligible overhead.
    """
    if not text or not _HAS_ESCAPE.search(text):
        return text
    return _ANSI_ESCAPE_RE.sub("", text)


def strip_tqdm(text: str) -> str:
    """Remove tqdm-style progress bar lines that use \\r for in-place updates.

    tqdm and similar libraries write progress updates like:
      10%|█         | 1/10 [00:01<00:09]\r
      20%|██        | 2/10 [00:02<00:08]\r
      ...
      100%|██████████| 10/10 [00:10<00:00]\r\nDone

    This function keeps only the last line of each \\r-terminated sequence,
    discarding intermediate progress updates that would otherwise clutter output.

    If a line ends with both \\r\\n, the \\r is stripped and the \\n is preserved.
    """
    if not text or "\r" not in text:
        return text

    # 第一步：把 \r\n 换成临时标记，这样可以区分"正常行结束"和"进度更新回车"
    # 使用 \x00 作为临时标记，它不会出现在正常的终端输出中
    temp = text.replace("\r\n", "\x00")

    # 第二步：按行分隔符分割，同时保留分隔符
    # 行分隔符可以是 \n（普通换行）或 \x00（原来的 \r\n）
    parts = re.split(r"([\n\x00])", temp)

    result_parts = []
    for i in range(0, len(parts), 2):
        content = parts[i]
        separator = parts[i + 1] if i + 1 < len(parts) else ""

        # 处理内容中的 \r：只保留最后一个非空的 \r 分隔段
        if "\r" in content:
            segments = content.split("\r")
            # 从后往前找第一个非空的段
            for seg in reversed(segments):
                if seg:
                    content = seg
                    break
            else:
                # 所有段都是空的
                content = ""

        result_parts.append(content)
        result_parts.append(separator)

    # 第三步：把临时标记换回 \n
    result = "".join(result_parts).replace("\x00", "\n")

    return result


def strip_cr(text: str) -> str:
    """Remove carriage returns, keeping only the final segment after each \\r.

    For lines like: "first\rsecond\rthird" (all on one line, with \\r to overwrite),
    this returns "third" — only the last "visible" content.

    Unlike strip_tqdm which handles multi-line progress output, this function
    handles inline \\r where the intent is to overwrite the current line from
    the beginning, preserving only the final content.
    """
    if not text or "\r" not in text:
        return text

    def process_line(line: str) -> str:
        if "\r" not in line:
            return line
        parts = line.split("\r")
        return parts[-1] if parts else line

    lines = text.split("\n")
    processed = [process_line(line) for line in lines]
    return "\n".join(processed)


def apply_output_filters(text: str, filters: List[str]) -> str:
    """Apply a sequence of output filters to text.

    Available filters:
    - "ansi": Remove ANSI escape sequences (colors, cursor moves, etc.)
    - "tqdm": Remove intermediate tqdm progress bar lines (keep only last)
    - "carriage_return": Remove inline carriage returns (keep final segment)

    Filters are applied in the order specified.
    """
    if not text or not filters:
        return text

    for filter_name in filters:
        if filter_name == "ansi":
            text = strip_ansi(text)
        elif filter_name == "tqdm":
            text = strip_tqdm(text)
        elif filter_name == "carriage_return":
            text = strip_cr(text)

    return text
