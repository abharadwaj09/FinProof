# Phase 1 design defaults

The original brief contained no tokens. These provisional values live in
`frontend/app/globals.css` and map to Tailwind utilities via `@theme inline`.

| Role | CSS value |
| --- | --- |
| background / foreground | #f8f9f6 / #162e35 |
| sidebar / accent | #112e35 / #a2e4c6 |
| primary / border | #096454 / #d9e1de |
| muted / muted foreground | #edf2ee / #53666a |
| verified / caveats / insufficient | #08604b / #874600 / #8e3442 |

Use Newsreader for headings and Inter for navigation, body copy and tabular
figures. Pair status colors with icons and text. Keep keyboard focus visible.
Below 48rem the rail becomes a two-column navigation grid. See /design for
interactive examples.
