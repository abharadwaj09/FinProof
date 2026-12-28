# Calculation and verification

## Program grammar

```ebnf
program = call ;
call = operation, "(", expression, ",", expression, { ",", expression }, ")" ;
expression = fact_id | call | constant ;
constant = "const(1,scalar)" | "const(360,days)" | "const(365,days)" ;
```

Whitespace between tokens is optional. An ID consists of ASCII letters,
digits, underscores or hyphens, includes an alphanumeric character and
cannot consist solely of digits. IDs refer to persisted facts in one ready
document. The only numeric constants are the closed typed pairs
`const(1,scalar)`, `const(360,days)` and `const(365,days)`; bare numeric
literals and arbitrary functions remain forbidden. Constants are never fact
references, operands or citations. Programs have
at most 4096 characters, 512 non-whitespace tokens and
`CALCULATION_MAX_DEPTH` nested calls (default 12, configurable from 1 to
64, including the outer call). Operations are case sensitive.

The structured question planner has additional, stricter limits: six levels
(including leaves), 15 operation nodes, at most eight distinct evidence
references, at most eight constant occurrences, and at most 16 total leaf
occurrences. A reference is identified by metric, fiscal period and requested
statement, matching the resolver's binding key. A role label does not create a
separate reference. Repeated evidence references still consume the total leaf
budget, and argument arity remains bounded. These limits do not establish
financial compatibility; source verification, dimensions, scope, periods and
independent recomputation must still pass.

## Arithmetic

Each leaf becomes its Decimal value times its positive integer scale.
The interpreter and verifier each use a private 34-significant-digit
Decimal context with round-half-even after each arithmetic operation.
Evaluation follows argument order. No display rounding feeds back into
the tree. Numeric results travel as decimal strings. The verifier compares
Decimal values exactly without tolerance. Percentage answers display two
decimal places with round-half-even. Other answers show the full result.

| Operation | Meaning and output |
| --- | --- |
| add(a,b), subtract(a,b) | Sum or difference in like units |
| average(a,b,…) | Sum divided by count, at least two like units |
| multiply(a,b) | Ratio times another quantity retains that quantity's unit. Money per share times a share count produces money |
| divide(a,b) | Like units produce a fractional ratio |
| ratio(a,b) | Two monetary amounts produce a fractional ratio |
| margin(a,b) | Two monetary amounts produce (a / b) × 100 percent |
| percent_change(new,old) | ((new − old) / old) × 100 percent |
| cagr(first,last) | ((last / first) raised to (1 / years) − 1) × 100 percent |

Growth requires direct fact IDs. Both inputs must represent the same
normalized metric in different periods of the same period type. CAGR
requires positive endpoints labeled FYyyyy, earlier date first. Years
are the difference between fiscal end-date calendar years, accommodating
52- and 53-week reporting years. A zero divisor yields a structured
`division_by_zero` failure. Invalid CAGR endpoints yield `invalid_cagr`.

Currency uses base units such as USD or USD/share. Counts have type
`number` and unit `count`. The ratio 0.25 means one quarter, while
25 with unit % is a percentage. No exchange-rate conversion occurs.

## Purchases-based cash conversion cycle

When the question explicitly calls for a purchases-derived measure, the
supported annual estimate is cost of revenue plus closing inventory minus
opening inventory. The cost must be a positive income-statement expense; the
inventory amounts must be nonnegative, distinct opening/closing balance-sheet
facts from consecutive fiscal years aligned to that annual cost. The derived
purchases amount must be positive. A purchases-based payable turnover or DPO
ratio additionally requires average payables from the same opening and closing
fiscal dates. This is an accounting estimate, not a reported purchases line;
inventory adjustments or differing accounting definitions may limit its use.
It must not be substituted automatically for a reported purchases figure.

Company, document, scope, accounting basis, statement roles, source cells,
units, independent arithmetic, and day-count convention remain checked.
Unsupported expressions or ambiguous period alignments are refused. The deterministic question planner supports named annual DIO, DSO, DPO and
cash conversion cycle requests with explicit fiscal-year selection. It uses
opening/closing balance averages, defaults to the 365-day convention unless
360 is requested, and requires the user to select cost of revenue or estimated
purchases for payable days. DSO uses total reported revenue rather than
unavailable credit sales. Mixed bases, reported purchases, quarterly or
multi-year comparisons and unsupported qualifiers cause clarification. The
formula and its definition note are deterministic; a model cannot override
these conventions. External benchmark coverage remains unmeasured.

## Explicit operating cash flow ratio

For a question naming the operating cash flow ratio and explicitly defining it
as operating cash flow divided by total current liabilities, FinProof computes
a dimensionless ratio for one fiscal year. The numerator must be the monetary
cash-flow-statement operating cash flow; the denominator must be positive total
current liabilities from the balance sheet. Both must have matching annual FY
labels and the same known fiscal end date in the same filing. When the flow
start date is available, its inclusive duration must represent an annual
calendar or 52/53-week fiscal year. The primary-statement annual FY column is
used when a start date is not extracted. Negative operating cash flow is valid.

The source cells, scales/currency, issuer, consolidated scope or other matching
scope, accounting basis, and restatement status still undergo the existing
verification. A missing definition, alternate denominator, average/opening
balance, percentage representation, adjustments, multiple years, or an
unsupported issuer reference must not silently change the formula. The
definition is included in the verified answer, and the plan is deterministic,
not provider-dependent.

## Server Python replay

For each otherwise-verified numeric calculation and direct lookup, the backend
generates deterministic Python from the same parsed tree and selected facts.
The exact program is run with a 34-digit half-even Decimal context in a
restricted, time-bounded child process. The generated source permits only the
approved `decimal` import, simple assignments, Decimal construction, the
calculation operators and a final result print. It exposes no file or network
APIs and does not accept model- or browser-authored source. The raw stdout and
exact program are returned to the browser.

The `python_replay` check must exactly match the calculation engine's Decimal
result. Generation failure, execution failure, timeout or mismatch withholds
the answer. This is a second arithmetic implementation over the same selected
facts; it does not replace PDF source-cell, extraction, unit, period or scope
verification. See [the execution boundary and limitations](server-python-replay.md).

## Verification

The verifier shares the parsed tree and independently walks it for
dimensions, time, scope and arithmetic. The ordered checks are

1. Every ID resolves within the requested document.
2. Open the PDF again and read words clipped to each stored box in page
   order. Compare with the raw cell after whitespace normalization.
   Missing files, unreadable pages, invalid boxes and mismatches fail.
3. Reparse raw values, validate currency and unit compatibility, check
   scale against recognized captions in the first six lines when present,
   and compare output type and unit. A missing caption limits scale
   validation to stored metadata. Percent, ratio and per-share use scale 1.
4. Check periods at each call. Annual stock/flow ratios may use two
   consecutive balance-sheet endpoints and an aligned annual flow. Day-count
   combinations require a shared fiscal interval and a shared 360/365 basis.
   Other mixed-period operations retain their ordinary compatibility rules.
5. Require one company, document, scope, basis and restatement state.
   Cross-statement operations are limited to independently supported shapes,
   including aligned annual stock/flow ratios and compatible day components.
6. Independently convert and recompute the entire tree and compare values.
7. Flag margins outside 0–100% or growth above 1000%, including nested
   operations.
8. Execute the exact backend-generated Decimal Python and require its result
   to match the calculation engine exactly.

Question scope checks normalize bounded evidence-request phrases (for example,
"calculate or extract the answer") without removing their trailing statement,
issuer, or segment references. Analyst-perspective text and historical-name
parentheticals remain visible to the closed grammar. Only an explicitly
curated issuer rename can extend the accepted company-name set; arbitrary
historical names and unrelated companies are not discarded. Alternate standard
statement titles, such as statement of financial position and statement of
income, are recognized by both the evidence resolver and question verifier.

A failure in checks 1–6 or 8 withholds the number and yields
`insufficient_evidence`. A plausibility warning alone yields
`verified_with_caveats`. Otherwise status is `verified`. These checks
establish consistency with the cited cells. They cannot certify the
original classification of a metric or the correctness of the filing.
