# Changelog

## 1.1.0 — 2026-12-11

- Closed the two declared Shorts audit gaps: Rank 6 duration re-measured at 56s (yt-dlp metadata, YouTube page JSON, and audio-stream ffprobe in agreement) and full Shorts audio verification (speech rate 219.8–264.7 WPM, loudness -21.2 to -13.1 LUFS, no silences at -35 dB; music/SFX presence honestly marked uncertain with evidence).
- Added a long-form audit of the ten most-viewed non-Shorts videos in `research/creator-patterns.md` (views/durations snapshot, scrub-sampled visual findings, caption and identity discipline) and lifted a long-form variant of the 5-beat pattern into the skill, with explicit limits (scrub-based, not linear; one video has no Hindi captions; no long-form WPM/loudness claimed).
- Zip and release naming: `professor-of-how-skill-v1.1.0.zip` (previous v1.0.1 remains published).

## 1.0.1 — 2026-12-11

- Renamed for discovery: the GitHub repository, skill, MCP server, and releases are now Professor Of How Skill (`professor-of-how-skill`, `professor-of-how-skill-mcp`), previously released as How It Works 3D (how-it-works-3d-skill v1.0.0). The old repository name redirects to the new one. Core MCP behaviour, geometry conventions, and test coverage are unchanged.
- Added a full repeated motion/audio audit of all ten Professor Of How Shorts in `research/creator-patterns.md`, with per-video evidence, honest gaps (one video's element duration never loaded in the audit browser; audio cadence/SFX not acoustically verified), and five cross-video pattern rules lifted into the skill (caption lockstep, middle-60%-is-mechanism, scale-context hard cuts, illustration-masquerading labels, audio-unverified-by-default).
- Updated zip and release naming to `professor-of-how-skill-v1.0.1.zip`.

## 1.0.0 — 2026-12-11

- Initial public release of the creator-neutral 3D explainer skill.
- Added optional MCP tools for beat planning, 3D point transforms, and perspective projection.
- Added dated channel-pattern research note, examples, installer, documentation, and tests.
