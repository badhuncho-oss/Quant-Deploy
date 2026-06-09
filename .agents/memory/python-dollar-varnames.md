---
name: Python dollar sign in variable names
description: Python does not allow $ in identifiers; caused SyntaxError in engine files.
---

## Rule
Never use `$` in Python variable names. `final_$`, `adj_$` etc. are syntax errors.

**Why:** Python's lexer does not permit `$` in identifiers. The error shows up at runtime (import time) not at write time, so it can be missed until the endpoint is first called.

**How to apply:** Use descriptive suffixes instead: `final_alloc`, `adj_dollars`, `final_dollars`.
