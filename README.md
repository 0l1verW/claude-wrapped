# Claude Wrapped

Turns a year with Claude into a tap-through story page in the style of Spotify Wrapped: up to 18 full-screen slides with an optional soundtrack, a quiz, a personality type and a 1080x1920 share card with a GitHub-style grid of active days.

One Python script, standard library only. It reads local data and uploads nothing.

## Data sources

- **Claude Code session logs** (`~/.claude/projects/**/*.jsonl`, or `$CLAUDE_CONFIG_DIR`), read automatically when present.
- **A claude.ai data export** (the `.zip`, the unzipped folder, or `conversations.json`), passed with `--chat`. Request it on claude.ai under Settings > Privacy > Export data.

## Usage

```bash
python3 scripts/wrapped.py [--chat <export>] [--name Alex] [--tz Europe/Berlin] [--year 2026]
```

| Option | Meaning |
| --- | --- |
| `--chat <path>` | claude.ai export (zip, folder or `conversations.json`) |
| `--name <name>` | name shown on the cover and card |
| `--tz <Area/City>` | time zone for peak hours and days |
| `--year <yyyy>` | year to summarize |
| `--out <dir>` | output folder (default `~/claude-wrapped/`) |
| `--no-code` | ignore Claude Code logs |
| `--no-open` | don't open the browser |
| `--demo` | build with made-up data to preview the look |

The page is written to `claude-wrapped-<year>.html`, with the raw stats in `claude-wrapped-<year>.json`.

Newer exports split projects into `projects/*.json`. Combine them into one `projects.json` array next to `conversations.json` so projects are counted.

## As a Claude skill

`SKILL.md` makes this folder usable as a Claude skill: zip the folder and upload it, or place it in your skills directory. Then type `/wrapped`.

## Privacy

The story page shows your first prompt of the year, project folder names and the longest chat's title, so keep it to yourself. The share card shows only numbers, the activity grid, top model, personality and top language. Generated pages are excluded from the repository by `.gitignore`.

## Files

- `scripts/wrapped.py`: scanning, export reading, stats, rendering
- `assets/story.html`: story player (including the model-mix slide), music and share-card renderer
- `SKILL.md`: instructions for Claude

## License

MIT, see [LICENSE](LICENSE).
