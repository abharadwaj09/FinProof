# FinProof AI design direction

## The one memorable element: the evidence trail
Every number in an answer is a clickable chip. Clicking it opens the PDF at the exact page with the figure highlighted, and shows that figure's verification checks beside it. Everything else stays quiet so this stands out.

## Colors
- Ink navy #0B1F33 (primary surfaces, text on light)
- Emerald #12A67A (verified, primary actions)
- Paper #F7F9FA (page background)
- Slate #5B6B7A (secondary text, borders)
- Evidence amber #F5C542 (PDF highlight only)
- Error red #D64545 (failed checks, insufficient evidence)

## Type
- Newsreader for headings and answers.
- Inter for the interface.
- Tabular numerals for every figure.
- Sentence case everywhere. No all-caps labels. Lines under 80 characters.

## Layout
- Left rail navigation: Library, Analyst, Statements, Benchmark.
- Analyst page: resizable split, chat on the left, PDF viewer and tabs (Evidence, Calculation, Verification) on the right.
- Left-aligned content. Dense but readable.

## Avoid
- Identical rounded cards everywhere, gradient washes, heavy shadows.
- Entrance animations on every section, hover effects on every card.
- Numbered section markers unless the content is a real sequence.

## Motion
Only in response to an action: a highlight appearing on the PDF, a check turning green, a panel opening. Respect reduced motion.

## Copy
Plain verbs, active voice. Errors say what went wrong and how to fix it, without apologizing. Empty screens invite an action, for example "Upload an annual report to start asking questions."

## Quality floor
Responsive to mobile, visible keyboard focus, WCAG AA contrast, loading and error states on every screen.
