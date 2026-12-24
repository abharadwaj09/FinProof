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
