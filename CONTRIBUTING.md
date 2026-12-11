# Contributing

Thanks for helping make short 3D explainers clearer, more accurate, and easier to build. This project is the Professor Of How Skill — a creator-neutral skill inspired by the pattern study of Professor Of How's short 3D explainers (see `research/creator-patterns.md`). Contributions can improve the skill, MCP utilities, examples, tests, or documentation.

## Before you start

- Open an issue for substantial changes so the approach can be discussed before you invest time.
- For science, engineering, medicine, history, or other factual changes, include sources that directly support the proposed wording. Distinguish settled facts, uncertainty, assumptions, and illustrative simplifications.
- Keep the project creator-neutral. Do not submit copied scripts, branding, characters, catchphrases, or signature assets from a channel.
- Do not add a “viral formula” claim, engagement manipulation, fabricated metrics, or unsupported health/crime advice.

## Development setup

Requirements: Python 3.11+ and `uv`.

```bash
cd mcp_server
uv sync --dev
uv run pytest -q
uv run python -m compileall -q explainer3d_mcp tests
```

The test suite should remain offline and deterministic (13 tests at v1.2.0). Add tests for invalid inputs, coordinate conventions, numeric edge cases, and exact timing totals when changing MCP tools. New motion tools: test midpoint interpolation, id consistency, fps/frame-count caps, easing. Render changes: smoke-render 1s at 180x320 and verify duration with ffprobe before merging.

## Code and documentation

- Keep MCP functions small, typed, deterministic, and explicit about coordinate conventions and limits.
- Do not fetch arbitrary URLs, execute supplied code, or add a network-facing server without a reviewed need and security rationale.
- Validate untrusted inputs, cap collection and text sizes, and return plain structured results.
- Keep skill guidance actionable; avoid provider-specific assumptions unless documented as optional.
- Update examples and README when a tool contract or installation path changes.
- Keep research snapshots dated and qualified. Never present a tracker count as live or infer causation from popularity.

## Pull requests

1. Describe the user-facing problem and the change.
2. Include relevant source links and what each source supports for factual edits.
3. Run the tests and compilation check above; report the actual commands and outcomes.
4. Keep one focused change per pull request when practical.
5. Do not commit credentials, personal data, generated media without rights, build outputs, or `.env` files.

By contributing, you agree that your contribution may be distributed under this repository’s MIT license.
