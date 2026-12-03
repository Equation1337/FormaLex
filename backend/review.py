"""Compare earlier text with the current draft without modifying unrelated text."""

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
import re


_HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*))?$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


@dataclass(frozen=True)
class _Block:
    start: int
    text: str
    headings: tuple
    kind: str

    @property
    def key(self):
        return self.headings, self.kind, self.text

    @property
    def label(self):
        if not self.headings:
            return "正文"
        return " / ".join(f"{name}（第 {order} 处）" if order > 1 else name
                          for _, name, order in self.headings)


def _markdown_blocks(text):
    """Keep raw line endings and associate blocks with their Markdown heading path."""
    blocks = []
    counts = Counter()
    headings = ()
    start = offset = 0
    active = False
    kind = "paragraph"
    fence = None

    def flush(end):
        nonlocal start, active
        if end > start:
            blocks.append(_Block(start, text[start:end], headings, kind))
        start = end
        active = False

    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        offset += len(raw)
        line_start = offset - len(raw)
        marker = _FENCE.fullmatch(line)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                flush(offset)
                fence = None
            continue
        if marker and (marker[1][0] == "~" or "`" not in marker[2]):
            if active:
                flush(line_start)
            kind = "fence"
            fence = marker[1]
            active = True
            continue
        heading = _HEADING.fullmatch(line)
        if heading:
            if active:
                flush(line_start)
            title = re.sub(r"[ \t]+#+[ \t]*$", "", (heading[2] or "").strip())[:160] or "章节"
            level = len(heading[1])
            parent = tuple(item for item in headings if item[0] < level)
            identity = parent, level, title
            counts[identity] += 1
            headings = (*parent, (level, title, counts[identity]))
            kind = "heading"
            flush(offset)
        elif not line.strip():
            if active:
                flush(line_start)
        else:
            kind = "paragraph"
            active = True
    if offset > start:
        if not active:
            kind = "spacing"
        flush(offset)
    return blocks


def _split_replace(old, new):
    """Separate adjacent substitutions when their block types and sections align."""
    return len(old) == len(new) and all((left.kind, left.headings) == (right.kind, right.headings)
                                        for left, right in zip(old, new))


def markdown_review(before, after):
    """Return public change records paired with their range in the current draft."""
    if before == after:
        return []
    old, new = _markdown_blocks(before), _markdown_blocks(after)
    old_offsets = [*(block.start for block in old), len(before)]
    new_offsets = [*(block.start for block in new), len(after)]
    changes = []

    def add(old_start, old_end, new_start, new_end):
        left = before[old_offsets[old_start]:old_offsets[old_end]]
        a, b = new_offsets[new_start], new_offsets[new_end]
        right = after[a:b]
        if left == right:
            return
        block = new[new_start] if new_start < new_end else old[old_start]
        change = "modified" if left and right else ("added" if right else "removed")
        part = dict(id=f"m-{old_start}-{old_end}-{new_start}-{new_end}", label=block.label,
                    kind="markdown", before=left, after=right, change=change, can_apply=True)
        changes.append((part, a, b))

    matcher = SequenceMatcher(None, [block.key for block in old], [block.key for block in new])
    for change, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if change == "equal":
            continue
        if change == "replace" and _split_replace(old[old_start:old_end], new[new_start:new_end]):
            for i, j in zip(range(old_start, old_end), range(new_start, new_end)):
                add(i, i + 1, j, j + 1)
        else:
            add(old_start, old_end, new_start, new_end)
    return changes


def word_review(template, before, after):
    parts = []
    for field in template["fields"]:
        key = field["key"]
        old, new = before[key], after[key]
        old_value, new_value = old["value"], new["value"]
        old_source, new_source = old.get("source"), new.get("source")
        old_status, new_status = old["status"], new["status"]
        if old == new:
            continue
        if old_value != new_value:
            change = "modified" if old_value and new_value else ("added" if new_value else "removed")
        else:
            change = "modified" if old_source != new_source else "review"
        parts.append(dict(id=key, label=field["label"], kind="word", change=change,
                          before=old_value, after=new_value, before_status=old_status, after_status=new_status,
                          before_source=old_source, after_source=new_source,
                          can_apply=(old_value, old_source) != (new_value, new_source)))
    return parts
