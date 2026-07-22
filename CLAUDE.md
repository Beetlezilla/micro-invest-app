# Micro Invest — project instructions for Claude Code

Loyalty-investing engine (Phase 1): Open Banking ingest → brand→listed-parent
mapping → rules engine → seamless daily auto-pull funding → order batching →
double-entry ledger. FastAPI app, encrypted SQLite (DPAPI-bound SQLCipher key),
TOTP auth, background scheduler. See [ARCHITECTURE.md](ARCHITECTURE.md).

## Context Navigation (Graphify)

### 3-Layer Query Rule
1. **First:** query `graphify-out/graph.json` or `graphify-out/wiki/index.md`
   to understand code structure and connections
2. **Second:** query the Obsidian vault for decisions, progress, and project context
3. **Third:** only read raw code files when editing
   or when the first two layers don't have the answer

### When to rebuild the graph
- After structural changes (new modules, major refactors)
- Headless: `graphify update .` — Skill: `/graphify . --update`
- The graph is persistent — NO need to rebuild every session

### Do NOT
- Don't manually modify files inside `graphify-out/`
- Don't re-read the entire codebase if the graph already has the information
