"""python3 -m grant_radar update  -> refresh site/data/opportunities.json"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .sources import FETCHERS, log

ROOT = Path(__file__).resolve().parent.parent
TITLE_WEIGHT = 3
RSS_KEEP_DAYS = 120  # feeds only list recent items, so remember them this long


def compile_profile(profile: dict):
    areas = []
    for area in profile.get("focus", []):
        patterns = [
            (kw, re.compile(
                r"(?<![A-Za-z0-9])" + re.escape(kw) + r"(?![A-Za-z0-9])",
                0 if kw.isupper() else re.I,  # all-caps keywords (CAREER) match case-sensitively
            ))
            for kw in area.get("keywords", [])
        ]
        areas.append((area["name"], float(area.get("weight", 1)), patterns))
    return areas


def score(opp: dict, areas) -> tuple[float, list[dict]]:
    total, matched = 0.0, []
    title, desc = opp["title"], opp.get("description", "")
    for name, weight, patterns in areas:
        hits, points = [], 0
        for kw, rx in patterns:
            in_title, in_desc = bool(rx.search(title)), bool(rx.search(desc))
            if in_title or in_desc:
                hits.append(kw)
                points += TITLE_WEIGHT if in_title else 1
        if hits:
            # diminishing returns: many keywords from one area should not swamp the rest
            total += weight * min(points, 6)
            matched.append({"area": name, "keywords": hits})
    return round(total, 1), matched


def merge(batches: list[list[dict]]) -> list[dict]:
    """Deduplicate. An NSF feed item matching a Grants.gov NSF record only adds its URL."""
    by_id: dict[str, dict] = {}
    nsf_by_number: dict[str, dict] = {}
    for batch in batches:
        for opp in batch:
            if opp["source"] == "grants.gov" and opp["agency_code"] == "NSF":
                nsf_by_number[opp["number"].replace("NSF ", "")] = opp
    for batch in batches:
        for opp in batch:
            twin = nsf_by_number.get(opp["number"]) if opp["source"] == "nsf.gov" else None
            if twin:
                twin["more_info_url"] = opp["url"]
                continue
            by_id.setdefault(opp["id"], opp)
    return list(by_id.values())


def update(args) -> int:
    profile = tomllib.loads(Path(args.profile).read_text())
    out_path = Path(args.out)
    previous = json.loads(out_path.read_text()) if out_path.exists() else {}
    prev_opps = {o["id"]: o for o in previous.get("opportunities", [])}
    today = date.today().isoformat()

    batches, source_status = [], {}
    for name, cfg in profile.get("sources", {}).items():
        if not cfg.get("enabled", True) or name not in FETCHERS:
            continue
        try:
            batch = FETCHERS[name](cfg)
            if batch is None:  # source not configured (e.g. no API key)
                source_status[name] = {"ok": False, "skipped": True}
                continue
            source_status[name] = {"ok": True, "count": len(batch)}
        except Exception as exc:
            log(f"{name}: FAILED: {exc}")
            source_status[name] = {"ok": False, "error": str(exc)[:200]}
            # keep what this source gave us last time instead of dropping it
            src = {"grants_gov": "grants.gov", "nsf_rss": "nsf.gov", "darpa_rss": "darpa.mil", "sam_gov": "sam.gov"}[name]
            batch = [o for o in prev_opps.values() if o["source"] == src]
        batches.append(batch)

    if not any(s.get("ok") and s.get("count") for s in source_status.values()):
        log("every source failed or was empty; leaving existing data untouched")
        return 1

    opps = merge(batches)
    current = {o["id"] for o in opps}
    # RSS feeds roll over quickly: carry forward recent feed items that dropped off
    cutoff = (date.today() - timedelta(days=RSS_KEEP_DAYS)).isoformat()
    for old in prev_opps.values():
        if old["id"] not in current and old["source"] in ("nsf.gov", "darpa.mil") and old.get("first_seen", "") >= cutoff:
            opps.append(old)

    areas = compile_profile(profile)
    filters = profile.get("filters", {})
    excluded = [x.lower() for x in filters.get("exclude_title", [])]
    kept = []
    for opp in opps:
        if any(x in opp["title"].lower() for x in excluded):
            continue
        if opp["close_date"] and opp["close_date"] < today:
            continue
        opp["score"], opp["matched"] = score(opp, areas)
        opp["first_seen"] = prev_opps.get(opp["id"], {}).get("first_seen", today)
        opp["is_new"] = bool(prev_opps) and opp["id"] not in prev_opps
        kept.append(opp)
    kept.sort(key=lambda o: (-o["score"], o["close_date"] or "9999", o["title"]))

    min_score = filters.get("min_score", 3)
    doc = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "previous_run": previous.get("generated_at", ""),
        "profile": {
            "summary": " ".join(profile.get("researcher", {}).get("summary", "").split()),
            "eligibility": profile.get("researcher", {}).get("eligibility", ""),
            "career_stage": profile.get("researcher", {}).get("career_stage", ""),
            "focus": [{"name": a["name"], "weight": a.get("weight", 1), "keywords": a["keywords"]}
                      for a in profile.get("focus", [])],
            "min_score": min_score,
        },
        "sources": source_status,
        "counts": {
            "total": len(kept),
            "relevant": sum(o["score"] >= min_score for o in kept),
            "new": sum(o["is_new"] for o in kept),
        },
        "opportunities": kept,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    log(f"wrote {out_path}: {doc['counts']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="grant_radar")
    sub = parser.add_subparsers(dest="cmd", required=True)
    up = sub.add_parser("update", help="fetch all sources and rewrite the data file")
    up.add_argument("--profile", default=str(ROOT / "profile.toml"))
    up.add_argument("--out", default=str(ROOT / "site" / "data" / "opportunities.json"))
    up.set_defaults(func=update)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
