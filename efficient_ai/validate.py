"""Check the database. Every function returns a list of error messages."""
import datetime
import re

import yaml

STATUSES = {
    "peer_reviewed": "Peer reviewed",
    "accepted": "Accepted, awaiting publication",
    "workshop": "Workshop",
    "technical_report": "Technical report",
    "preprint": "Preprint",
}
REQUIRED = ("id", "title", "authors", "date", "added_on", "status", "venue", "venue_short",
            "year", "subcategories", "contribution", "paper_url", "verified_by")
OPTIONAL = {"aliases", "et_al", "efficiency", "limitations", "arxiv", "doi", "code_url", "related",
            "volume", "pages", "venue_type", "quoted", "history"}
CLAIM_REQUIRED = ("claim", "baseline", "source")
CLAIM_OPTIONAL = {"model", "hardware", "conditions"}
LAB_REQUIRED = ("name", "type", "organization", "people", "focus", "url", "verified_by")


def normalize_title(title):
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def _is_url(value):
    return isinstance(value, str) and re.fullmatch(r"https://[^\s|<>()]+", value) is not None


def check_papers(papers, taxonomy):
    errors = []
    known = {sub for category in taxonomy for sub in category["subcategories"]}
    ids = {p.get("id") for p in papers}
    seen = {}
    for number, paper in enumerate(papers, 1):
        name = paper.get("id") or f"entry {number}"
        missing = [f for f in REQUIRED if not paper.get(f)]
        if missing:
            errors.append(f"{name}: missing {', '.join(missing)}")
            continue
        unknown = set(paper) - set(REQUIRED) - OPTIONAL
        if unknown:
            errors.append(f"{name}: unknown fields {sorted(unknown)}")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", paper["id"]):
            errors.append(f"{name}: id must use lowercase letters, digits, dots and hyphens")
        if paper["status"] not in STATUSES:
            errors.append(f"{name}: unknown status {paper['status']!r}")
        for field in ("date", "added_on"):
            if type(paper[field]) is not datetime.date:
                errors.append(f"{name}: {field} must be a YYYY-MM-DD date")
        if not isinstance(paper["year"], int):
            errors.append(f"{name}: year must be a number")
        for sub in paper["subcategories"]:
            if sub not in known:
                errors.append(f"{name}: unknown subcategory {sub!r}")
        for other in paper.get("related", []):
            if other not in ids or other == paper["id"]:
                errors.append(f"{name}: related paper {other!r} is not another entry")
        urls = [paper["paper_url"], *paper["verified_by"]]
        if "code_url" in paper:
            urls.append(paper["code_url"])
        for claim in paper.get("efficiency", []):
            lacking = [f for f in CLAIM_REQUIRED if not claim.get(f)]
            if lacking:
                errors.append(f"{name}: efficiency claim is missing {', '.join(lacking)}")
            if set(claim) - set(CLAIM_REQUIRED) - CLAIM_OPTIONAL:
                errors.append(f"{name}: efficiency claim has unknown fields")
            if claim.get("source"):
                urls.append(claim["source"])
        errors += [f"{name}: not a valid https URL: {u!r}" for u in urls if not _is_url(u)]
        # An id, title, arXiv id or DOI may belong to one entry only.
        keys = {("id", paper["id"])}
        keys |= {("title", normalize_title(t)) for t in [paper["title"], *paper.get("aliases", [])]}
        if paper.get("arxiv"):
            keys.add(("arXiv id", str(paper["arxiv"])))
        if paper.get("doi"):
            keys.add(("DOI", paper["doi"].lower()))
        for key in sorted(keys):
            if key in seen:
                errors.append(f"{name}: same {key[0]} as {seen[key]}")
            seen[key] = name
    return errors


def check_labs(labs):
    errors, names = [], set()
    for number, lab in enumerate(labs, 1):
        name = lab.get("name") or f"lab {number}"
        missing = [f for f in LAB_REQUIRED if lab.get(f) in (None, "")]
        if missing:
            errors.append(f"{name}: missing {', '.join(missing)}")
            continue
        if lab["type"] not in ("industry", "university"):
            errors.append(f"{name}: type must be industry or university")
        errors += [f"{name}: not a valid https URL: {lab[f]!r}"
                   for f in ("url", "verified_by") if not _is_url(lab[f])]
        if name in names:
            errors.append(f"{name}: listed twice")
        names.add(name)
    return errors


def check_discovery(settings, taxonomy):
    known = {sub for category in taxonomy for sub in category["subcategories"]}
    errors = [f"discovery: unknown subcategory {s!r}" for s in settings["phrases"] if s not in known]
    errors += [f"discovery: unknown main topic {t!r}" for t in settings["main_topics"] if t not in {c["id"] for c in taxonomy}]
    for short, venue in settings["venues"].items():
        try:
            re.compile(venue["match"])
        except re.error as error:
            errors.append(f"discovery: bad pattern for {short}: {error}")
    return errors


def check_config(config, taxonomy):
    pages = {c["id"] for c in taxonomy}
    subs = [s for c in taxonomy for s in c["subcategories"]]
    errors = [f"taxonomy: subcategory id {s!r} is used twice" for s in sorted(set(subs)) if subs.count(s) > 1]
    for topic in config["focus_topics"]:
        if topic["page"] not in pages:
            errors.append(f"config: unknown page {topic['page']!r}")
        errors += [f"config: unknown subcategory {s!r}" for s in topic["subcategories"] if s not in subs]
    return errors


def check_nothing_removed(old_yaml, papers):
    """Papers may be edited but never dropped, so readers do not lose older work."""
    kept = {p["id"] for p in papers}
    return [f"{p['id']}: was removed; papers must stay in data/papers.yaml"
            for p in yaml.safe_load(old_yaml) or [] if p["id"] not in kept]


def check_all(db):
    return (check_config(db["config"], db["taxonomy"])
            + check_papers(db["papers"], db["taxonomy"])
            + check_labs(db["labs"])
            + check_discovery(db["discovery"], db["taxonomy"]))
