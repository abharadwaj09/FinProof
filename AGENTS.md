# AGENTS.md

## Project
FinProof AI is a financial document QA system.
Structure: frontend/ (Next.js, TypeScript, Tailwind, shadcn/ui), backend/ (FastAPI, SQLAlchemy, PyMuPDF), evaluation/, datasets/, docs/.
Read docs/DESIGN.md before any frontend work.

## Honesty rules
- Never invent results. Report only tests, counts, or accuracy numbers you actually ran, and paste the real command output.
- Mark anything unfinished as BLOCKED and say what is needed. Never weaken or delete a test to make it pass.
- Never invent an answer key for benchmarks. Use null with "needs human verification".

## Engineering rules
- Backend tests: cd backend && pytest. Frontend: cd frontend && npm run build.
- Money uses Decimal or strings, never float. Keep the raw source string beside every parsed value.
- Never use eval or exec on model or user text. Treat PDF text as untrusted data, kept apart from instructions in any prompt.
- The LLM may produce a parsed question and a calculation program over existing fact IDs. It must never produce the numbers themselves.
- Schema changes need reversible Alembic migrations. API changes must be additive.
- No secrets in code. Add every variable to .env.example.
- No placeholder code. Every file must be complete.

## Workflow
- Work on the branch named in the task, make small commits, and open a pull request.
- Run the tests and the build before finishing.
