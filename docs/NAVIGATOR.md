# Documentation Navigator

Quick-reference map to all cortex documentation.

## By Topic

### Getting Started
- [README](../README.md) — Project overview, installation, quick start
- [Getting Started Guide](guides/getting-started.md) — First steps walkthrough
- [TUI Quick Start](guides/tui-quick-start.md) — Launch and navigate the TUI

### Architecture
- [Architecture Overview](architecture/README.md) — System design and module map
- [Master Architecture](architecture/MASTER_ARCHITECTURE.md) — Comprehensive technical reference
- [Skill Recommendation Engine](architecture/skill-recommendation-engine.md) — Two-layer recommendation pipeline
- [Visual Summary](architecture/VISUAL_SUMMARY.txt) — ASCII architecture diagrams
- [Quick Reference](architecture/quick-reference.md) — Architecture at a glance

### AI & Intelligence
- [AI Intelligence Features](AI_INTELLIGENCE.md) — Three intelligence levels overview
- [AI & LLM Guide](guides/ai/README.md) — LLM setup, pricing, configuration
- [LLM Quick Reference](guides/ai/LLM_QUICK_REFERENCE.md) — Copy-paste configs
- [LLM Intelligence Guide](guides/ai/LLM_INTELLIGENCE_GUIDE.md) — Complete LLM guide
- [Watch Mode Tutorial](tutorials/ai-watch-mode.md) — Real-time monitoring walkthrough

### Skills
- [Cortex Custom Skills](reference/cortex-skills.md) — The 16 first-party skills built into Cortex
- [Skills Guide](guides/skills.md) — Skill management and usage
- [Skill Showcase](reference/skill-showcase.md) — Curated skill highlights across all installed skills
- [Skills TUI Integration](guides/skills-tui-integration.md) — Skills in the TUI

> Skill authoring tutorial has moved to the published site at `site/tutorials/skill-authoring.md`.

### TUI
- [TUI Guide](guides/tui.md) — Full TUI documentation
- [TUI Quick Start](guides/tui-quick-start.md) — Getting started with the TUI
- [TUI Integration](guides/tui-integration.md) — Embedding and extending
- [TUI Tutorial](tutorials/getting-started-tui.md) — Step-by-step TUI walkthrough

### Configuration & Reference
- [Configuration Reference](reference/configuration.md) — All config files and schemas
- [Settings Files Catalog](settings-files.md) — Complete file listing
- [CLI Commands](guides/commands.md) — Full command reference
- [bin/ Utilities](reference/bin-utilities.md) — Agent-facing tools
- [scripts/ Utilities](reference/scripts-utilities.md) — Maintenance scripts

### Hooks & Integrations
- [Hooks Guide](guides/hooks.md) — Hook installation and authoring
- [Integrations](guides/integrations.md) — External tool connections
- [MCP Guides](guides/mcp/) — MCP server setup
- [Tmux Orchestration](guides/tmux-orchestration.md) — Driving sibling agents and processes via `cortex tmux`

### Development Plans
- [Multi-Specialist Review](development/plans/multi-specialist-review.md) — Parallel specialist code review with citation verification
- [Debugging Skills Remediation](development/plans/debugging-skills-remediation.md): Modernize systematic debugging and root-cause tracing

### Design Notes
- [Project-scoped Skills](development/design/project-scoped-skills.md) — `.agents/skills` indirection, `.cortex/manifest.yaml`, drift detection, TUI mark mode
- [Skill Suites](development/design/skill-suites.md) — the `-suite` meta-skill composition pattern, six reusable parts, execution-model axis, and roadmap

### Tutorials
- [Tutorial Index](tutorials/index.md) — All tutorials
- [CI/CD Integration](tutorials/ci-cd-integration.md) — Pipeline setup
- [Learning Paths](tutorials/learning-paths/) — Structured learning

## By Audience

| Audience | Start here |
|----------|------------|
| New user | [Getting Started](guides/getting-started.md) → [TUI Quick Start](guides/tui-quick-start.md) |
| Skill author | See `site/tutorials/skill-authoring.md` in the published site |
| AI/LLM user | [AI Intelligence](AI_INTELLIGENCE.md) → [LLM Quick Reference](guides/ai/LLM_QUICK_REFERENCE.md) |
| Contributor | [CONTRIBUTING](../CONTRIBUTING.md) → [Architecture](architecture/README.md) |
