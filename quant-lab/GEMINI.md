---
title: AI Integration Guidelines (Gemini / multi-model)
tags: [lab/governance, ai/guidelines, status/scaffold]
status: scaffold
created: 2026-06-25
links: ["[[README.md]]", "[[AGENT_API_CONTEXT.md]]"]
---

# AI Integration Guidelines

Operating rules for any AI agent (Gemini, Claude, etc.) contributing to the
Quant-Lab. These are guardrails, not suggestions.

## Non-negotiables
1. **Zero-drift firewall.** Never edit, import-with-side-effects, or install into
   the Production Engine (`xtrade/`, the 3.14 interpreter). All work happens
   under `quant-lab/` in its **3.11 venv**.
2. **Lean dependencies.** Do not add packages casually. New deps go in
   `requirements.txt` with a one-line justification, and the lock file is
   regenerated. OpenBB stays **core + yfinance**, never `[all]`.
3. **Library vs notebook.** Reusable logic lives in `src/` behind the contracts
   in [[AGENT_API_CONTEXT.md]]. Notebooks orchestrate; they do not hide logic.
4. **Plug-and-play only.** New strategies implement `BaseStrategy` and register
   themselves — never hardcode a strategy into the engine.
5. **Determinism.** Market data is snapshotted before use; runs are reproducible.

## Knowledge graph (Obsidian / RAG)
- Every generated `.md` (research note, paper digest, governance log) **must**
  carry YAML frontmatter: `title`, `tags`, `status`, `created`, `links`.
- Use `tags` namespaces: `strategy/*`, `indicator/*`, `status/*`, `lab/*`.
- Interlink theory → code with wikilinks, e.g. `[[kama_bbands_v1.py]]`.
- This corpus IS the long-term RAG memory — write for future retrieval.

## Where things go
| Intent | Destination |
|--------|-------------|
| New strategy | `src/strategies/<name>.py` + register + a `research/` note |
| Paper ingestion | `digest-research-paper/<slug>.md` (digest) |
| Reusable skill | `.agents/skills/` |
| Generated tearsheet | `reports/` (gitignored artifact) |
