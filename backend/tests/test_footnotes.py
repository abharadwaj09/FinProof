from app.footnotes import links


def test_reference_lists_and_numbered_notes():
    pages = [
        "Statement",
        "Notes to consolidated financial statements\n1. Policies\nFrom the report\n3. Inventory\nCosts",
        "Item 9. Other matters\n3. Unrelated",
    ]
    a, b = links("Inventories (Notes 1 and 3)", 0, pages)
    assert a.excerpt == "1. Policies\nFrom the report"
    assert b.pdf_page_index == 1 and b.excerpt == "3. Inventory\nCosts"
    assert links("Shares 3", 0, pages) == []
    assert not links("Taxes (Note 9)", 0, pages)[0].excerpt


def test_note_column_and_conflicting_headings():
    pages = [
        "Note\nReference\nNumber",
        "Note 2.1 Revenue\nReported text",
        "Note 2.1 Expenses\nDetail",
    ]
    assert links("Sales 2.1", 0, pages)[0].excerpt is None
    assert links("Sales 2.1", 0, pages[:2])[0].excerpt == pages[1]
    assert not links("Sales", 0, pages)


def test_local_marker_requires_a_unique_legend():
    assert (
        links("Debt (a)", 0, ["Debt (a)\n(a) Includes loans"])[0].excerpt
        == "(a) Includes loans"
    )
    assert links("Debt (1)", 0, ["Debt (1)\n(1)\n(1)"])[0].excerpt is None
    assert links("Sales*", 0, ["* Includes exports"])[0].pdf_page_index == 0


def _item(number="4", title="Cash", page=1, kind="footnote_heading", doc="d"):
    from types import SimpleNamespace

    return SimpleNamespace(
        document_id=doc,
        disclosure_id=f"{doc}-{number}-{page}-{kind}",
        note_number=number,
        note_title=title,
        pdf_page_index=page,
        evidence_type=kind,
        source_section="notes",
        text=title,
        bbox=[1, 2, 3, 4],
    )


def _link(kind):
    from types import SimpleNamespace

    return SimpleNamespace(link_type=kind)


def test_numbered_reference_can_only_attach_to_exact_indexed_heading():
    from app.footnotes import attach_indexed_note_links

    notes = links("Cash (Note 4)", 0, ["Statement", "Note 4 — Cash\nDetails"])
    heading = _item()
    rows = [
        (_link("explicit_note_marker"), _item(kind="footnote_table_cell")),
        (_link("explicit_note_marker"), _item(page=2)),
        (_link("explicit_note_marker"), _item(title="Debt")),
        (_link("explicit_note_marker"), _item(doc="foreign")),
        (_link("explicit_note_marker"), heading),
    ]
    result = attach_indexed_note_links(notes, rows, "d")
    assert len(result) == 1
    assert result[0].relation_status == "indexed_reference"
    assert result[0].disclosure_id == heading.disclosure_id
    assert result[0].bbox == heading.bbox


def test_unresolved_marker_never_inherits_stale_link_or_topic_guess():
    from app.footnotes import attach_indexed_note_links

    notes = links(
        "Cash (Note 4)",
        0,
        ["Statement", "Note 4 — Cash\nDetails", "Note 4 — Debt\nOther"],
    )
    result = attach_indexed_note_links(
        notes,
        [
            (_link("explicit_note_marker"), _item()),
            (_link("section_topic_match"), _item(number="5")),
        ],
        "d",
    )
    assert len(result) == 1
    assert result[0].relation_status == "unresolved_marker"
    assert result[0].disclosure_id is None
    assert result[0].excerpt is None
    assert result[0].pdf_page_index is None


def test_topic_candidate_is_not_an_explicit_reference():
    from app.footnotes import attach_indexed_note_links

    result = attach_indexed_note_links(
        [],
        [
            (_link("section_topic_match"), _item(kind="footnote_table_cell")),
            (_link("section_topic_match"), _item()),
        ],
        "d",
    )
    assert len(result) == 1
    assert result[0].relation_status == "topic_candidate"
    assert result[0].link_type == "section_topic_match"
    assert result[0].disclosure_id == _item().disclosure_id


def test_write_side_links_only_exact_heading_and_never_guesses_unresolved():
    from types import SimpleNamespace

    from app.disclosures import link_statement_facts

    doc = SimpleNamespace(document_id="d")
    fact = SimpleNamespace(
        document_id="d",
        fact_id="f",
        metric_raw="Cash (Note 4)",
        metric_normalized="cash",
        pdf_page_index=0,
    )
    stored = []
    db = SimpleNamespace(add=stored.append)
    items = [_item(kind="footnote_table_cell"), _item(), _item(doc="foreign")]
    link_statement_facts(db, doc, [fact], items, ["Statement", "Note 4 — Cash"])
    assert len(stored) == 1
    assert stored[0].disclosure_id == _item().disclosure_id
    assert stored[0].link_type == "explicit_note_marker"
    stored.clear()
    link_statement_facts(
        db, doc, [fact], items, ["Statement", "Note 4 — Cash", "Note 4 — Debt"]
    )
    assert stored == []
