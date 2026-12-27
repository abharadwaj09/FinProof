# Calculation and verification

## Program grammar

```ebnf
program = call ;
call = operation, "(", expression, ",", expression, { ",", expression }, ")" ;
expression = fact_id | call | constant ;
constant = "const", "(", value, ",", unit, ")" ;
```

Whitespace between tokens is optional. An ID consists of ASCII letters,
digits, underscores or hyphens, includes an alphanumeric character and
cannot consist solely of digits. IDs refer to persisted facts in one ready
document. Only the closed typed constant pairs `const(1,scalar)`,
`const(360,days)` and `const(365,days)` are supported. A bare numeric
literal or arbitrary function is not allowed. Programs have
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
4. Check periods at each call. Apart from growth, only subtraction,
   division and averaging of the same metric and period type may span
   different periods.
5. Require one company, document, scope, basis and restatement state.
   Only margin and ratio can span statements or sections, and only for
   two monetary facts from the same period.
6. Independently convert and recompute the entire tree and compare values.
7. Flag margins outside 0–100% or growth above 1000%, including nested
   operations.

A failure in checks 1–6 withholds the number and yields
`insufficient_evidence`. A plausibility warning alone yields
`verified_with_caveats`. Otherwise status is `verified`. These checks
establish consistency with the cited cells. They cannot certify the
original classification of a metric or the correctness of the filing.
