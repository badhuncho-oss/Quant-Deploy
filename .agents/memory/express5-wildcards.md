---
name: Express 5 wildcard syntax
description: Express 5 / path-to-regexp v8 requires curly-brace wildcard syntax.
---

## Rule
Use `router.all("/broker{/*path}", handler)` — NOT `router.all("/broker/*", handler)`.

**Why:** Express 5 upgraded to path-to-regexp v8 which changed wildcard syntax. The old `/*` form throws a SyntaxError at startup.

**How to apply:** Any catch-all proxy route must use `{/*path}` or `{/*}` suffix.
