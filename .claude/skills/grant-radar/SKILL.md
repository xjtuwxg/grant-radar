---
name: grant-radar
description: Find and triage research funding opportunities (NSF, DARPA, ONR, AFOSR, ARO, DOE, NASA, NIH and other US federal sponsors) for the user's research focus areas, using their Grant Radar feed. Use whenever the user asks what grants, solicitations, BAAs, CFPs or funding opportunities are open, new, or due soon; whether a program fits their work; what to apply to next; or for a funding digest, even if they do not say "grant radar".
---

# Grant Radar

The user maintains a feed of open federal funding opportunities, refreshed about
every two weeks and pre-scored by keyword against their focus areas. Your job is
the part keywords cannot do: read the candidates, judge real fit, and give a
short, ranked, honest answer.

## Getting the data

Run the bundled script (standard-library Python; it reads the published feed and
falls back to the local copy in the repo):

```bash
python3 <this-skill-dir>/scripts/query.py --summary
```

`--summary` returns the researcher profile (summary, eligibility, career stage,
focus areas with keywords), counts, and `generated_at`. Read it first: the
profile is the definition of "relevant", and the date tells you how stale the
feed is. If it is older than about three weeks, say so.

Then query. Useful forms:

```bash
query.py                                  # top matches by score
query.py --new                            # first seen in the latest update
query.py --since 2026-11-15               # posted or first seen since a date
query.py --agency DARPA --agency ONR      # NSF, DARPA, ONR, AFOSR, ARO, DOE, NASA, NIH, DOD, ...
query.py --due-within 45 --sort deadline  # upcoming deadlines
query.py --keyword "formal verification" --all   # search everything, ignoring score
query.py --area security --limit 40
query.py --id grants.gov:364294 --full    # full description + eligibility for one item
```

Output is JSON: `matched` (how many passed the filters), `shown`, and
`opportunities` with `id`, `title`, `agency_code`, `number`, `score`, `matched`
(focus area -> keywords hit), `close_date` (empty means rolling or unknown; see
`close_note`), `is_new`, `url`, award amounts when known, and a description
excerpt.

## How to triage

1. Cast a wide net, then narrow. The score is only a keyword count: a high score
   can be a false positive (an education or workforce program that mentions
   "cybersecurity"), and a real fit can score low or zero (a broad BAA or a core
   program whose synopsis is generic). When the question is open-ended, also run
   one or two `--keyword ... --all` searches using terms from the profile, and
   look at broad agency announcements from DOD offices.
2. For anything you intend to recommend, fetch it with `--id ... --full` and
   check it against the profile: topic fit, eligibility (institution type,
   career stage, citizenship or clearance requirements), instrument (grant vs
   contract vs prize), award size, and whether the deadline is realistic.
3. The feed holds synopses, not full solicitations. If a decision hinges on a
   detail (limited submission, required letter of intent, page limits), open the
   opportunity's `url` or `more_info_url` and read the solicitation, or say that
   it needs checking.
4. Never invent deadlines, amounts or program names. If a field is empty, say
   it is not in the feed.

## Answer format

Lead with the shortlist, best fit first, usually 3 to 8 items. For each: title
as a link, agency and number, deadline (with days remaining) or "rolling",
award size if known, one sentence on why it fits this researcher, and any
catch (eligibility, LOI, limited submission). After the list, add a line on
near misses worth a glance and anything you excluded that the user might have
expected. State the feed date once.

## Scope and maintenance

- Sources: Grants.gov (all agencies), NSF and DARPA RSS feeds, and SAM.gov when
  an API key is configured. Foundations, industry programs and state funding are
  not covered; say so if asked.
- Many DARPA and ONR BAAs are posted only on SAM.gov. If `sources.sam_gov` in
  the summary is skipped, mention that DOD coverage is partial.
- Focus areas, keywords, watched agencies and the minimum score live in
  `profile.toml` at the repository root. If the user wants different topics, or
  keeps getting noise on one keyword, edit that file and run
  `python3 -m grant_radar update` from the repository root to rebuild the feed.
