# Grant Radar

A small, dependency-free pipeline that collects open US federal funding
opportunities, scores them against your research focus areas, and publishes

- a browsable page (GitHub Pages), and
- a JSON feed an AI agent can query through the bundled `grant-radar` skill.

```
profile.toml ──► python -m grant_radar update ──► site/data/opportunities.json ──► GitHub Pages
 (focus areas,        (GitHub Action, 1st & 15th)            │
  sources)                                                   └──► .claude/skills/grant-radar (agent)
```

## Sources

| Source | Covers | Key needed |
| --- | --- | --- |
| Grants.gov API | NSF, ONR, AFOSR, ARO, DARPA grants, DOE, NASA, NIH, DHS, NIST, … | no |
| NSF RSS | newest NSF program announcements | no |
| DARPA RSS | DARPA opportunities page (BAAs, RFIs, YFA, pitch days) | no |
| SAM.gov API | DOD BAAs that never reach Grants.gov | free `SAM_API_KEY` (optional; untested without a key) |

Everything from the watched agencies is kept; other agencies are included when
they match one of the `search_terms`. Add a source by writing a fetcher in
[grant_radar/sources.py](grant_radar/sources.py) and registering it in `FETCHERS`.

## Set your focus areas

Edit [profile.toml](profile.toml): the researcher summary (read by the agent),
focus areas with keywords and weights, title exclusions, watched agencies and
search terms. Then rebuild:

```bash
python3 -m grant_radar update
```

Needs Python 3.11+ and nothing else. Preview the page locally:

```bash
python3 -m http.server 8765 --directory site
```

## Publish on GitHub Pages

1. Push this repository to GitHub.
2. Repository **Settings → Pages → Source: GitHub Actions**.
3. Run the **Update grant radar** workflow once (Actions tab). After that it
   runs on the 1st and 15th of every month, commits the refreshed
   `site/data/opportunities.json`, and redeploys the page.
4. Optional: add a `SAM_API_KEY` repository secret to enable SAM.gov.

Note that a public repository and Pages site expose `profile.toml` and the feed.

## Use it from an AI agent

The skill lives in [.claude/skills/grant-radar](.claude/skills/grant-radar), so
Claude Code picks it up automatically inside this folder. To have it everywhere:

```bash
ln -s "$PWD/.claude/skills/grant-radar" ~/.claude/skills/grant-radar
```

Then ask things like "what new funding opportunities fit my work?" or "which
DARPA and ONR calls are due in the next 60 days?". The agent calls
`scripts/query.py`, which reads the published feed (set `GRANT_RADAR_URL` or edit
`DEFAULT_URL` in the script if your Pages URL differs) and falls back to the
local copy. You can run it by hand too:

```bash
python3 .claude/skills/grant-radar/scripts/query.py --new --limit 10
```
