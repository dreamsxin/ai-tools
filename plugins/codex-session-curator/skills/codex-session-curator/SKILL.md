---
name: codex-session-curator
description: Open the local Codex Session Curator to search Codex tasks, manually select user and assistant turns, estimate context size, and export a verbatim or deterministic compact Markdown handoff bundle. Use when the user asks to choose conversation records, compress exported Codex history, prepare selected context for another account or model, or audit what will be copied. This skill does not modify Codex tasks or intercept built-in compaction.
---

# Codex Session Curator

Use the repository's local selector instead of editing Codex SQLite or rollout files.

## Launch

1. Resolve the plugin root as three directories above this `SKILL.md`.
2. Start `<plugin-root>/scripts/launch_curator.py` in a long-lived shell process.
3. Read the `Curator: http://127.0.0.1:<port>/` line from stdout and give the URL to the user. The launcher opens the system browser by default.
4. Keep the process running while the user selects and exports records. Stop it only after the user is done or asks to close it.

PowerShell:

```powershell
python "<plugin-root>\scripts\launch_curator.py"
```

Use `--no-open` when another browser tool will open the printed URL. Set `AI_TOOLS_HOME` when the plugin cannot locate the repository from the current workspace.

## Behavior

- Keep secret redaction enabled unless the user explicitly requests `--no-redact` for a trusted local export.
- Use `verbatim` for exact selected visible messages.
- Use `compact` to remove known environment envelopes, retain all selected user messages, keep the final assistant response per turn, and apply the configured assistant character limit.
- Treat exported bundles as sensitive local files even after redaction.
- Report the generated `curated_bundle.md` path after export.

## Boundaries

- Do not claim this plugin changes the built-in Codex compact-task UI.
- Do not write into `state_5.sqlite`, session rollout JSONL, or other Codex internal state.
- Do not describe deterministic compact mode as an AI summary.
