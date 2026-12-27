# Server-executed Python calculation replay

## Contract

For every verified numeric calculation and direct numeric lookup, FinProof now:

1. Completes the existing source-PDF, unit, period, scope, recomputation and plausibility checks.
2. Generates deterministic Python from the same parsed calculation tree and the same verified fact objects used by the calculation engine.
3. Executes that exact source on the backend.
4. Compares the returned Decimal value exactly with the existing engine's Decimal result.
5. Adds a \`python_replay\` verification check. A result is marked \`verified\` or \`verified_with_caveats\` only if this check also passes.
6. Returns the exact executed source and stdout in \`python_code\` and \`python_output\`. The Analyst page renders and downloads those response fields; it does not generate a second version in the browser.

The generated program uses the same 34-significant-digit, round-half-even Decimal context as the calculation engine. It includes only the verified numeric inputs, deterministic intermediate expressions and final output. Source labels in comments are restricted to normalized metric identifiers, fiscal periods and page numbers.

## Restricted execution boundary

This is a deterministic template compiler, not an LLM-authored Python feature. The generator accepts only the backend's parsed \`Call\`/\`Const\` tree and document-owned fact mapping. It does not accept a source-code string from the question, browser, or model.

Before execution, an AST allowlist accepts only:
- One \`from decimal import ...\` statement with the approved Decimal context names.
- One 34-digit half-even \`localcontext\` block.
- Simple assignments to generated variable names.
- Decimal construction from literal values.
- Basic arithmetic operators used by the calculation grammar.
- One final \`print(result)\`.

Attributes, subscripts, function definitions, loops, comprehensions, arbitrary calls, arbitrary imports, file APIs and networking APIs are rejected. The child interpreter runs with \`-I -S\`, a minimal environment, a temporary working directory, only a restricted \`__import__\` hook for \`decimal\` and \`print\` in its builtins, and a two-second process timeout. Output is size-limited and must parse as one finite Decimal.

This is a constrained runner for FinProof-generated code, not a general-purpose sandbox for arbitrary user Python. Do not expose it as a code-execution API. If OS-level hostile-code isolation is ever required, use a dedicated container or sandbox service with kernel-enforced filesystem, network, CPU and memory controls.

## Failure behavior

- Existing verification failure: no Python replay is attempted and the result remains withheld.
- Generation, validation, process, timeout or output failure: \`python_replay\` fails and the result is withheld.
- Decimal mismatch: \`python_replay\` fails and the result is withheld.
- Exact match: the check passes and the exact source/output are returned to the browser.

A successful Python replay proves arithmetic parity between two implementations over the same selected inputs. It does not independently prove that extraction selected the correct financial line; source-cell, scope, period and unit verification remain mandatory.

## Model-generated code

Model-authored Python is intentionally not part of this change. The model does not write executable code, and no new AI dependency is introduced. A future program-aided planner would require a separate design, operation allowlist, adversarial test suite and fresh blind evaluation before use.
