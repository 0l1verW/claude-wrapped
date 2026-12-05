---
name: wrapped
description: Use when someone types /wrapped or asks for "Claude Wrapped", "my year with Claude", or a Spotify Wrapped style recap of how they used Claude. Builds a tap-through story page with a quiz, personality and share card from Claude Code logs and/or a claude.ai export.
---

# Claude Wrapped

Turns a person's year with Claude into a story they tap through like Wrapped: up to 18 full-screen slides with an optional soundtrack, ending on a 1080x1920 share card. One Python script, standard library only. Read-only, nothing uploaded.

Two data sources, merged into one story:

- **Claude Code session logs** (`~/.claude/projects/**/*.jsonl`, or `$CLAUDE_CONFIG_DIR`). Read automatically when they exist.
- **A claude.ai data export** (the `.zip`, the unzipped folder, or `conversations.json`). Only when the person gives one.

## Run it

1. Find out where you are.
   - **Claude Code on their computer:** their logs are at `~/.claude`. An export is optional.
   - **A cloud sandbox or the Claude app** (no `~/.claude/projects`): the story needs their claude.ai export. If they haven't attached one, explain how to get it (below) and stop.

2. Work out the export, if any.
   - A path or an attached file they gave: pass it with `--chat`.
   - They say they downloaded it but give no path: look for the newest `data-*.zip` in `~/Downloads`, name the file you found, and confirm before reading it. It holds their private chats.

3. Ask nothing else unless it's missing and matters. Their name is optional (`--name`). Use their time zone if you know it (`--tz Europe/Berlin`), since peak hours and days depend on it; otherwise the computer's zone is used.

4. Build it:

   ```bash
   python3 "<skill folder>/scripts/wrapped.py" [--chat "<export>"] [--name Alex] [--tz Area/City] [--year 2026]
   ```

   - Prints progress to stderr and the page path to stdout, and opens the page in a browser. Add `--no-open` in a sandbox.
   - `--out <dir>` sets the folder (default `~/claude-wrapped/`). `--no-code` ignores Claude Code logs. `--demo` builds with made-up data, useful to preview the look.
   - Exit code 2 means no activity in that year: suggest the export, or an earlier `--year`.
   - If the export can't be read, it still builds from Claude Code logs and says why. Tell them.
   - Large histories take a minute or two; tell them it's scanning.

5. Deliver it.
   - On their computer: give the path to `claude-wrapped-<year>.html`.
   - In a sandbox: send the HTML file to them (and nothing else from the output folder unless asked).

6. Tease without spoiling: read `claude-wrapped-<year>.json` and mention one or two things (hours, top model) and that a personality waits at the end. Tell them to tap "Sound off" at the top to turn the music on.

7. If `coverage.partial` is true, add one line: Claude Code deletes sessions older than 30 days by default, so the coding part starts on `coverage.codeFirstDay`. Setting `"cleanupPeriodDays": 400` in `~/.claude/settings.json` keeps a full year next time. Don't change it unless asked. A claude.ai export fills in chats for the whole year.

## Getting the claude.ai export

On claude.ai or Claude Desktop: Settings > Privacy > Export data. Anthropic emails a download link (it expires after 24 hours; the phone apps can't request it). On Team and Enterprise plans an owner may need to allow exports. No need to unzip.

## What's in the story

Cover; first prompt of the year (typed out); days active with a year heatmap and longest streak; a guess-your-hours quiz; hours; prompts and words (in novels); top model; model mix (every model with reply count and share, a month-by-month stacked chart, and the month the main model switched); top projects; the Claude app (chats, messages, files, projects, longest chat; export only); most-played skills and connectors; Claude's toolbox; languages and genres; the Claude clock (24-hour radial, peak hour); biggest day; the receipts (please, thank you, "You're absolutely right", compliments, apologies, "still broken"); tokens processed; personality (8 types plus a four-letter code: Night/Day, Builder/Talker, Wide/Focused, Marathons/Sprints); share card in four colors, with a GitHub-style grid of active days.

**Instagram Story:** the last slide has an "Instagram Story" button. It opens a panel with 6 story frames (1080x1920: cover, hours, top model or chats, model mix, personality, card) in the card color the person picked. Tapping a frame opens the phone's share sheet (pick Instagram, then Story); where sharing isn't supported the frames download instead. "Share all frames" posts them as a series. "Make video" records a 15-second video with crossfades and the soundtrack (MP4 in Safari and recent Chrome, WebM elsewhere). Like the card, the frames show no prompts, project names or chat titles. When delivering, mention that this works best when the page is opened on the phone.

Slides without data are skipped. A chat-only story has no model, tools, languages or tokens slides because the export doesn't carry them.

Controls: tap right to go forward, left to go back, hold to pause. Arrow keys, space, `p` and `m` on desktop.

## Privacy

The page shows the first prompt, project folder names and the longest chat's title. The share card shows only numbers, a GitHub-style grid of active days, top model, personality and top language, so it's safe to post. Say so if asked.

## How numbers are made

- **Hours:** wall-clock minutes with activity, gaps over 10 minutes cut, parallel sessions counted once.
- **Prompts:** human-typed messages only; tool results, system reminders and slash-command wrappers are skipped. Slash commands count toward "most-played".
- **Models/tokens:** assistant messages deduplicated by message id; ids that differ only by date suffix are merged under one name (`merge_models`). The model mix counts replies per model and per month. The claude.ai export usually doesn't say which model answered; when a message or chat carries a `model` field it is counted too. No prices are estimated.
- **Genres:** each session or chat is tagged with its strongest keyword theme (see `THEMES` in the script).
- **Personality:** highest of eight scores (session length, project and language spread, delegation to subagents/skills/MCP, chat share, night share, streak, politeness). Tweak `PERSONAS` and `persona()` to taste.
- The export format isn't documented; the reader accepts message text either as `text` or as `content` blocks. If a real export reads as zero chats, inspect its `conversations.json` against `scan_chat()`.

## Tokens, costs and models: real numbers only

Show tokens, costs and the model mix only when the data really contains them. Never estimate, extrapolate or guess them, not even labeled as an estimate.

- **Where real numbers come from:** token counts and models are in Claude Code logs (`usage` and `model` on assistant messages). The claude.ai export has neither: no token counts, and usually no field saying which model answered. Model names that appear in chat text are things the person wrote about, not metadata, so never count them.
- **When they're missing:** leave the slides out (the script already skips them when `tokens.total` is 0 or `models` is empty). Don't add a replacement slide built from word counts, character counts or release dates.
- **Costs:** never show a price. On a subscription the person pays a flat fee whatever they use, and an API-rate figure would be a made-up comparison. If they ask, say so and point them to Settings > Usage on claude.ai.
- **If the person asks why tokens or the model mix are missing,** explain in a few sentences: the export doesn't record them; Claude Code logs would add them. If they ask how much they really used, say that visible text greatly understates it, because every reply re-reads the whole chat, and attachments, thinking and tool calls also use tokens. Give no number.
- The word count ("words" and "novels") is real, counted from the text, and stays.

## Files

- `scripts/wrapped.py`: scanning, export reading, stats, rendering.
- `assets/story.html`: the story player, music, and share-card renderer. The script inlines the stats into it, so the output is one self-contained file.
