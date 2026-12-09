#!/usr/bin/env python3
"""Query the Grant Radar feed. Standard library only.

Examples:
  query.py --summary
  query.py --new
  query.py --agency DARPA --agency ONR --due-within 60
  query.py --keyword fuzzing --all --limit 40
  query.py --id grants.gov:364294 --full
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

# Published feed. Override with GRANT_RADAR_URL (a URL or a local file path).
DEFAULT_URL = "https://xjtuwxg.github.io/grant-radar/data/opportunities.json"
LOCAL = Path(__file__).resolve().parents[4] / "site" / "data" / "opportunities.json"

ALIASES = {  # friendly names -> Grants.gov agency-code prefixes
    "DARPA": "DOD-DARPA", "ONR": "DOD-ONR", "AFOSR": "DOD-AFOSR", "AFRL": "DOD-AFRL",
    "ARO": "DOD-AMC", "ARL": "DOD-AMC", "ARMY": "DOD-AMC", "NRL": "DOD-ONR-NRL",
    "NIST": "DOC-NIST", "NIH": "HHS-NIH", "DOE": ("DOE", "PAMS"),
}


def load(source: str | None) -> tuple[dict, str]:
    candidates = [source] if source else [os.environ.get("GRANT_RADAR_URL"), DEFAULT_URL, str(LOCAL)]
    errors = []
    for src in filter(None, candidates):
        try:
            if src.startswith(("http://", "https://")):
                req = urllib.request.Request(src, headers={"User-Agent": "grant-radar-query/0.1"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.load(resp), src
            return json.loads(Path(src).expanduser().read_text()), src
        except Exception as exc:
            errors.append(f"{src}: {exc}")
    sys.exit("Could not load the feed:\n  " + "\n  ".join(errors))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", help="feed URL or file (default: published feed, then local copy)")
    p.add_argument("--summary", action="store_true", help="print profile, counts and freshness only")
    p.add_argument("--all", action="store_true", help="include opportunities below the profile's min score")
    p.add_argument("--min-score", type=float, help="override the minimum score")
    p.add_argument("--new", action="store_true", help="only opportunities first seen in the latest update")
    p.add_argument("--since", metavar="YYYY-MM-DD", help="only opportunities first seen or posted on/after this date")
    p.add_argument("--agency", action="append", default=[], help="agency name or code prefix (NSF, DARPA, ONR, DOD, ...); repeatable")
    p.add_argument("--keyword", action="append", default=[], help="must appear in title/description; repeatable (all must match)")
    p.add_argument("--area", action="append", default=[], help="focus-area name substring; repeatable (any)")
    p.add_argument("--due-within", type=int, metavar="DAYS", help="deadline within N days")
    p.add_argument("--status", choices=["posted", "forecasted"])
    p.add_argument("--id", action="append", default=[], help="exact opportunity id; repeatable")
    p.add_argument("--sort", choices=["score", "deadline", "posted"], default="score")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--full", action="store_true", help="include full description and eligibility text")
    args = p.parse_args()

    doc, src = load(args.source)
    header = {
        "feed": src,
        "generated_at": doc["generated_at"],
        "previous_run": doc.get("previous_run", ""),
        "counts": doc["counts"],
        "sources": doc.get("sources", {}),
        "profile": doc["profile"],
    }
    if args.summary:
        json.dump(header, sys.stdout, indent=1, ensure_ascii=False)
        print()
        return

    min_score = args.min_score if args.min_score is not None else (0 if args.all or args.id else doc["profile"].get("min_score", 3))
    prefixes: list[str] = []
    for a in args.agency:
        alias = ALIASES.get(a.upper(), a.upper())
        prefixes.extend(alias if isinstance(alias, tuple) else [alias])
    today = date.today()
    horizon = (today + timedelta(days=args.due_within)).isoformat() if args.due_within is not None else None

    rows = []
    for o in doc["opportunities"]:
        text = f"{o['title']} {o.get('description', '')} {o.get('number', '')}".lower()
        if args.id and o["id"] not in args.id:
            continue
        if o["score"] < min_score:
            continue
        if args.new and not o.get("is_new"):
            continue
        if args.since and max(o.get("first_seen", ""), o.get("open_date", "")) < args.since:
            continue
        if prefixes and not (o["agency_code"].upper().startswith(tuple(prefixes))
                             or any(pre in o["agency"].upper() for pre in prefixes)):
            continue
        if any(k.lower() not in text for k in args.keyword):
            continue
        if args.area and not any(a.lower() in m["area"].lower() for a in args.area for m in o["matched"]):
            continue
        if horizon and not (o["close_date"] and today.isoformat() <= o["close_date"] <= horizon):
            continue
        if args.status and o["status"] != args.status:
            continue
        rows.append(o)

    if args.sort == "deadline":
        rows.sort(key=lambda o: o["close_date"] or "9999")
    elif args.sort == "posted":
        rows.sort(key=lambda o: o.get("open_date", ""), reverse=True)
    else:
        rows.sort(key=lambda o: -o["score"])

    total = len(rows)
    out = []
    for o in rows[: args.limit]:
        item = {k: o[k] for k in ("id", "title", "agency", "agency_code", "number", "status", "score",
                                   "open_date", "close_date", "close_note", "is_new", "first_seen", "url")}
        item["matched"] = {m["area"]: m["keywords"] for m in o["matched"]}
        for k in ("award_ceiling", "award_floor", "estimated_funding", "more_info_url", "instruments"):
            if o.get(k):
                item[k] = o[k]
        desc = o.get("description", "")
        item["description"] = desc if args.full else (desc[:400] + (" …" if len(desc) > 400 else ""))
        if args.full:
            item["eligibility"] = o.get("eligibility", "")
        out.append(item)

    json.dump({"generated_at": doc["generated_at"], "matched": total, "shown": len(out), "opportunities": out},
              sys.stdout, indent=1, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
