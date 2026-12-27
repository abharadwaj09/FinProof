# Evidence relationship audit — phase 23C.1

Existing numeric answer verification and abstention rules are unchanged.

- `FactDisclosureLink` stores persisted fact/disclosure IDs, a link type, and a
  confidence score. These are index relationships, not independent source proof.
- `DisclosureItem` stores indexed headings, text and cells with document and
  location metadata. A reference to a heading does not establish a relationship
  to every cell in that note.
- `FactRelation` represents fact-to-fact relationships but does not itself carry
  a verified source span. Narrative claims have their own source verification.

The first hardening step resolves explicit numbered note markers only to a unique
matching heading in the same document, on the indexed page, with the same note
number and normalized title. Ambiguous/missing references abstain from attaching
a disclosure; topic matching cannot substitute for a numbered marker. Old
persisted links are rechecked at read time, without rewriting historical data.

The fact detail API and evidence trail distinguish indexed references, unresolved
markers and topic candidates. Topic candidates are discovery aids, not verified
relationships. Neither a heading reference nor a topic match proves a
qualification, definition, contradiction, or financial statement breakdown.

Remaining 23C work: independently reopen source spans before asserting verified
edges; define relation-specific validation and provenance; integrate validated
relations into answer traces. The full frozen benchmark (23B), general table
hierarchies (23D), legal evidence (23E) and OCR (23F) remain separate work.
