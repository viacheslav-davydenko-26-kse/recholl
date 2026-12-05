from recholl.notes.parse import parse_note


def test_frontmatter_fields_and_body() -> None:
    note = parse_note(
        "---\ntitle: 'Lists'\nprogram: CS201\ntags:\n  - CS201\n  - '#python'\nurls:\n"
        "  - https://x.y\n---\n# A\ntext\n"
    )
    assert (note.title, note.course, note.tags) == ("Lists", "CS201", ("CS201", "python"))
    assert [s.heading for s in note.sections] == [("A",)]
    assert note.sections[0].blocks[0].text == "text"


def test_frontmatter_inline_list_and_plain_string() -> None:
    assert parse_note('---\ntags: [a, "b"]\n---\n').tags == ("a", "b")
    assert parse_note("---\ntags: todo\n---\n").tags == ("todo",)


def test_frontmatter_without_closing_line_is_body() -> None:
    note = parse_note("---\ntitle: x\nsome text")
    assert note.title is None
    assert "title: x" in note.sections[0].blocks[0].text


def test_frontmatter_odd_lines_do_not_crash() -> None:
    note = parse_note("---\n: nothing\n  - orphan item\n???\ntitle:\n  nested: 1\n---\nbody")
    assert note.title is None
    assert note.sections[0].blocks[0].text == "body"


def test_heading_paths_and_closing_hashes() -> None:
    note = parse_note("intro\n# A ##\n### C\n## B\n#  Two   words\n#nottag\n")
    assert [(s.heading, s.level) for s in note.sections] == [
        ((), 0),
        (("A",), 1),
        (("A", "C"), 3),
        (("A", "B"), 2),
        (("Two words",), 1),
    ]
    assert note.sections[-1].blocks[0].text == "#nottag"


def test_comment_lines_in_fences_are_not_headings() -> None:
    text = "# A\n```python\n# comment\nx = 1\n```\n~~~~\n# also code\n~~~\n~~~~\n# B\n"
    note = parse_note(text)
    assert [s.heading for s in note.sections] == [("A",), ("B",)]
    blocks = note.sections[0].blocks
    assert [b.kind for b in blocks] == ["code", "code"]
    assert blocks[1].text == "~~~~\n# also code\n~~~\n~~~~"


def test_unclosed_fence_runs_to_end() -> None:
    note = parse_note("# A\n```\n# not a heading\n![[kept.png]]")
    assert len(note.sections) == 1
    assert note.sections[0].blocks[0].text == "```\n# not a heading\n![[kept.png]]"
    assert not note.sections[0].had_embed


def test_blocks_tables_code_and_paragraphs() -> None:
    text = "# A\npara one\n- item\n\t- nested\n| a | b |\n|---|---|\nafter\n\nsecond\n```\nc\n```\n"
    kinds = [(b.kind, b.text) for b in parse_note(text).sections[0].blocks]
    assert kinds == [
        ("para", "para one\n- item\n\t- nested"),
        ("table", "| a | b |\n|---|---|"),
        ("para", "after"),
        ("para", "second"),
        ("code", "```\nc\n```"),
    ]


def test_embeds_and_images_are_removed() -> None:
    text = "# A\nsee ![[x.png]] here\n![alt](i.png)\n<IMG src='a.png'>\n# B\nplain"
    a, b = parse_note(text).sections
    assert a.had_embed and not b.had_embed
    assert [blk.text for blk in a.blocks] == ["see  here"]


def test_reference_links_become_text() -> None:
    text = "# Git\nFounder — [Linus Torvalds][1.1.1.]\n\n[1.1.1.]: https://e.org/x\n\n`a[i][j]`"
    texts = [b.text for b in parse_note(text).sections[0].blocks]
    assert texts == ["Founder — Linus Torvalds", "`a[i][j]`"]


def test_crlf_and_bom() -> None:
    note = parse_note("﻿---\r\ntitle: T\r\n---\r\n# H\r\nline\r\n")
    assert note.title == "T"
    assert note.sections[0].blocks[0].text == "line"


def test_footnotes_and_prose_labels_are_kept() -> None:
    text = "# A\nClaim[^1] words.\n\n[^1]: Source: footnote.\n\n[Note]: this line stays\n"
    texts = [b.text for b in parse_note(text).sections[0].blocks]
    assert texts == ["Claim[^1] words.", "[^1]: Source: footnote.", "[Note]: this line stays"]


def test_indented_and_bare_headings() -> None:
    assert [s.heading for s in parse_note("  # Indented\ntext").sections] == [("Indented",)]
    assert [s.heading for s in parse_note("#\nbody").sections] == [()]


def test_image_with_parentheses_in_url() -> None:
    section = parse_note("# A\nwords ![a](x_(1).png) after").sections[0]
    assert section.had_embed and section.blocks[0].text == "words  after"
