# How It Works 3D

An open, agent-usable skill for turning a well-sourced “how does it work?” question into a short, buildable 3D explainer. It combines claim-first research, a clear cause-and-effect story, practical 3D maths, and a review checklist for the storyboard or render.

This is an original, creator-neutral toolkit—not a copy of any channel. It borrows broad lessons about clarity and payoff, not another creator’s branding, character, scripts, catchphrases, or signature edits. No skill can guarantee viral reach.

## What’s included

- `skill/how-it-works-3d/SKILL.md` — portable instructions for an AI agent.
- `mcp_server/` — optional local MCP tools for timed beat plans, 3D Euler transforms, and perspective projection.
- `research/creator-patterns.md` — a dated, qualified review of ten high-view Professor Of How Shorts plus an external explainer reference.
- `examples/` — sample inputs and outputs.
- `scripts/install_skill.py` — installer for Claude Code and Google Antigravity.
- `CONTRIBUTING.md` — setup, tests, and contribution guide.

The MCP server does not fetch sources, fact-check claims, create a video, or call an image-generation API. Your agent uses media tools available to it. Claims must still be checked against reliable sources.

## Install the skill

Download `how-it-works-3d-skill-v1.0.0.zip` from [GitHub Releases](https://github.com/bhedanikhilkumar-code/how-it-works-3d-skill/releases/latest). Unzip it and place the `how-it-works-3d` folder in your agent’s skill directory, or attach `SKILL.md` as project instructions.

For a local clone:

```bash
git clone https://github.com/bhedanikhilkumar-code/how-it-works-3d-skill.git
cd how-it-works-3d-skill
```

### Claude Code

```bash
python3 scripts/install_skill.py --agent claude-code
python3 scripts/install_skill.py --agent claude-code --scope project --project /path/to/project
```

Global destination: `~/.claude/skills/how-it-works-3d/`; project scope: `.claude/skills/how-it-works-3d/`.

### Google Antigravity

```bash
python3 scripts/install_skill.py --agent antigravity
python3 scripts/install_skill.py --agent antigravity --scope project --project /path/to/workspace
```

Global destination: `~/.gemini/antigravity/skills/how-it-works-3d/`; project scope: `.agents/skills/how-it-works-3d/`. Refresh the agent if it does not discover the skill.

For another agent, install `SKILL.md` in its supported skill directory or attach it to the project; directory conventions differ.

## Optional MCP server

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
cd mcp_server
uv sync --dev
uv run pytest -q
```

Register the local stdio server with your MCP client. Example for Claude Code:

```bash
claude mcp add --transport stdio how-it-works-3d -- uv --directory /ABSOLUTE/PATH/how-it-works-3d-skill/mcp_server run how-it-works-3d-mcp
```

Example MCP JSON:

```json
{
  "mcpServers": {
    "how-it-works-3d": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/how-it-works-3d-skill/mcp_server", "run", "how-it-works-3d-mcp"]
    }
  }
}
```

Tools:

- `make_explainer_plan` allocates a requested runtime across five story beats. It formats supplied claims but does not verify them.
- `transform_3d_points` applies scale, X-then-Y-then-Z Euler rotations, and translation.
- `project_3d_points` projects world coordinates through a perspective camera into normalized screen coordinates.

See [`examples/`](examples/). The server uses local stdio, opens no network port, and needs no API key.

## A good first prompt

> Make a 30-second portrait explainer answering “How does a fish extract oxygen from water?” First check reliable biology sources. Give me the claim ledger, then a five-beat storyboard with narration, labels, camera/action notes, and sources per factual beat. Keep the gill mechanism accurate, identify simplifications, and do not imitate a specific creator.

## Research note

The initial review is dated 10 December 2026. It records tracker views as a snapshot, reads transcripts for the ten matched channel Shorts, and documents limits of visual review. It does not claim repeated full-motion viewing or that any one style choice caused popularity. See [`research/creator-patterns.md`](research/creator-patterns.md).

## Contributing

Read [`CONTRIBUTING.md`](CONTRIBUTING.md). The project is MIT-licensed; see [`LICENSE`](LICENSE).
