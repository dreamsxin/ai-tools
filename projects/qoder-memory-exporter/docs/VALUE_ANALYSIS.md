# Qoder Export Value Analysis

## Conclusion

Qoder memory export is worth building before any Codex import feature.

## Why Memories Are Valuable

Qoder stores durable project knowledge as Markdown files under `~/.qoder/memories`. On this machine the structure includes many project-scoped memories across categories such as project introductions, tech stacks, runtime environments, build commands, task summaries, and historical reference files.

This is higher-signal than raw chat logs because it is already curated memory. It can be pasted into Codex or another model with much less transcript noise.

## Recommended MVP

- Export only `~/.qoder/memories/**/*.md`
- Preserve original Markdown body and frontmatter-derived title/keywords
- Group output by project and category
- Generate `copy_paste_bundle.md` for direct model import
- Generate `manifest.json` for future tooling
- Redact common secrets by default

## Not In MVP

- Do not write into Codex internal state
- Do not import into Qoder
- Do not export auth/config/cache directories
- Do not export Qoder transcript by default

## Later Options

- Add transcript export behind `--include-transcripts`
- Add project-context generation, such as `PROJECT_CONTEXT.md`
- Add filtering by date, keyword, project, and category
- Add duplicate detection across similar memory files
