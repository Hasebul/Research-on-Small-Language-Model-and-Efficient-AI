"""Weekly search: find new papers, confirm venues, and edit data/papers.yaml.

Only facts from arXiv and OpenAlex are written. Summaries are sentences quoted from
the abstract, so no language model is needed and nothing is invented.
"""
import datetime
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .data import ROOT, load, load_all
from .validate import normalize_title

ARXIV = "https://export.arxiv.org/api/query"
OPENALEX = "https://api.openalex.org/works"
USER_AGENT = "awesome-efficient-ai weekly update"
ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
PAGE = 200


class SourceError(Exception):
    """A paper source could not be read."""


def fetch(url, attempts=6):
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            code = getattr(error, "code", None)
            if attempt == attempts - 1 or (code and code != 429 and code < 500):
                raise SourceError(f"{url.split('?')[0]}: {error}") from error
            time.sleep(10 * 2 ** attempt)  # 10 to 160 seconds; arXiv often limits bursts


# --- arXiv -----------------------------------------------------------------

def parse_arxiv(xml):
    papers = []
    for entry in ET.fromstring(xml).findall("a:entry", ATOM):
        def text(tag):
            return " ".join((entry.findtext(tag, "", ATOM)).split())
        match = re.search(r"arxiv\.org/abs/(.+?)(?:v\d+)?$", text("a:id"))
        if not match:
            raise SourceError(f"arXiv returned an error: {text('a:summary')}")
        papers.append({
            "arxiv": match[1],
            "title": text("a:title"),
            "abstract": text("a:summary"),
            "comment": text("x:comment"),
            "date": datetime.date.fromisoformat(text("a:published")[:10]),
            "authors": [" ".join(a.findtext("a:name", "", ATOM).split())
                        for a in entry.findall("a:author", ATOM)],
        })
    return papers


def search_arxiv(phrases, categories, start, end):
    query = "({}) AND ({}) AND submittedDate:[{:%Y%m%d}0000 TO {:%Y%m%d}2359]".format(
        " OR ".join(f'abs:"{p}"' for p in phrases),
        " OR ".join(f"cat:{c}" for c in categories), start, end)
    found, offset = [], 0
    while True:
        page = parse_arxiv(fetch(ARXIV + "?" + urllib.parse.urlencode({
            "search_query": query, "start": offset, "max_results": PAGE,
            "sortBy": "submittedDate", "sortOrder": "descending"})))
        found += page
        time.sleep(3)  # arXiv asks for at most one request every three seconds
        if len(page) < PAGE:
            return found
        offset += PAGE


def arxiv_by_id(ids):
    found = []
    for start in range(0, len(ids), 100):
        found += parse_arxiv(fetch(ARXIV + "?" + urllib.parse.urlencode(
            {"id_list": ",".join(ids[start:start + 100]), "max_results": 100})))
        time.sleep(3)
    return {p["arxiv"]: p for p in found}


# --- classification --------------------------------------------------------

def plain(text):
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def count_words(text, words):
    return sum(text.count(f" {plain(w).strip()} ") for w in words)


def classify(paper, settings, accepted):
    """Return the subtopics a paper belongs to, strongest first, or an empty list."""
    title, abstract = plain(paper["title"]), plain(paper["abstract"])
    if not count_words(title + abstract, settings["model_words"]) or count_words(title + abstract, settings["efficiency_words"]) < 2:
        return []
    in_title, in_abstract = [], []
    for sub, words in settings["phrases"].items():
        if count_words(title, words):
            in_title.append(sub)
        elif count_words(abstract, words) >= 2:
            in_abstract.append(sub)
    if in_title or (accepted and in_abstract):
        return in_title + in_abstract
    return []


def summary_sentence(abstract):
    """The first sentence that says what the authors did, quoted without changes."""
    sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", abstract)
    verbs = r"\b(we|this paper|this work)\b[^.]{0,40}\b(propose|present|introduce|develop|design|describe|study|show)s?\b"
    return next((s for s in sentences if re.search(verbs, s, re.I)), sentences[0])


def code_link(paper):
    match = re.search(r"https?://github\.com/([\w-]+/[\w.-]+)", f"{paper['abstract']} {paper['comment']}")
    return f"https://github.com/{match[1].rstrip('.').removesuffix('.git')}" if match else None


# --- venues ----------------------------------------------------------------

def venue_from_comment(comment, venues):
    """Read an acceptance from the authors' arXiv note. Returns None unless it is clear."""
    if re.search(r"submi(t|ss)|under review|in review|reject|withdraw", comment, re.I):
        return None
    for short, info in venues.items():
        match = re.search(rf"(?<![A-Za-z]){short}(?:\s+main)?[\s'’\-]*((?:20)?\d\d)(?!\d)", comment)
        if not match:
            continue
        stated = re.search(r"accept|to appear|appears? (in|at)|publish|camera.?ready|proceedings", comment, re.I)
        if not (stated or match.start() == 0):
            return None
        year = int(match[1]) if len(match[1]) == 4 else 2000 + int(match[1])
        full = f"{info['name']} ({short} {year})"
        if re.search(r"workshop", comment, re.I):
            return {"status": "workshop", "venue": f"Workshop at {full}", "venue_short": f"{short} Workshop", "year": year}
        if re.search(r"findings", comment, re.I):
            return {"status": "accepted", "venue": f"Findings, {full}", "venue_short": f"{short} Findings", "year": year}
        return {"status": "accepted", "venue": full, "venue_short": short, "year": year}
    return None


def venue_from_openalex(works, title, venues):
    """Find a proceedings record with exactly the same title at a known venue."""
    for work in works:
        location = work.get("primary_location") or {}
        raw = location.get("raw_source_name") or ""
        if (normalize_title(work.get("title") or "") != normalize_title(title)
                or work.get("type") not in ("conference-paper", "article") or re.search("workshop", raw, re.I)):
            continue
        for short, info in venues.items():
            if not re.search(info["match"], raw):
                continue
            biblio, doi = work.get("biblio") or {}, (work.get("doi") or "").removeprefix("https://doi.org/")
            result = {"status": "peer_reviewed", "venue": raw,
                      "venue_short": f"{short} Findings" if raw.startswith("Findings") else short,
                      "year": work["publication_year"], "source": "https://openalex.org/" + work["id"].split("/")[-1]}
            if biblio.get("volume"):
                result["volume"] = str(biblio["volume"])
            if biblio.get("first_page") and biblio.get("last_page"):
                result["pages"] = f"{biblio['first_page']}-{biblio['last_page']}"
            if doi and "arxiv" not in doi.lower():
                result["doi"] = doi
            return result
    return None


def search_openalex(title):
    words = " ".join(re.sub(r"[^\w\s-]", " ", title).split())
    time.sleep(0.2)
    return json.loads(fetch(OPENALEX + "?" + urllib.parse.urlencode({
        "filter": f"title.search:{words}", "per-page": 10,
        "select": "id,doi,title,type,publication_year,biblio,primary_location"})))["results"]


# --- database edits --------------------------------------------------------

ORDER = ("id", "title", "aliases", "authors", "et_al", "date", "added_on", "status", "venue", "venue_short",
         "venue_type", "year", "volume", "pages", "doi", "subcategories", "contribution", "quoted", "efficiency",
         "limitations", "paper_url", "arxiv", "code_url", "related", "verified_by", "history")


def _scalar(value):
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, datetime.date)):
        return str(value)
    return json.dumps(value, ensure_ascii=False)


def to_yaml(paper):
    """One database entry as text, with fields in a fixed order."""
    lines = []
    for field in ORDER:
        if field not in paper:
            continue
        value = paper[field]
        if isinstance(value, list) and value and isinstance(value[0], dict):
            lines.append(f"  {field}:")
            for item in value:
                pairs = [f"{k}: {_scalar(v)}" for k, v in item.items()]
                lines += [f"    - {pairs[0]}", *(f"      {pair}" for pair in pairs[1:])]
        elif isinstance(value, list):
            lines.append(f"  {field}: [{', '.join(map(_scalar, value))}]")
        else:
            lines.append(f"  {field}: {_scalar(value)}")
    return "- " + "\n".join(lines)[2:] + "\n"


def edit_database(text, updated, new):
    """Replace changed entries and append new ones; every other line stays as it was."""
    head, *entries = re.split(r"(?m)^(?=- id: )", text)
    changed = {p["id"]: to_yaml(p) for p in updated}
    for index, entry in enumerate(entries):
        entry_id = entry.splitlines()[0].removeprefix("- id: ").strip().strip('"')
        entries[index] = changed.pop(entry_id, entry)
    if changed:
        raise ValueError(f"entries not found: {sorted(changed)}")
    if entries and not entries[-1].endswith("\n"):
        entries[-1] += "\n"
    return head + "".join(entries) + "".join(map(to_yaml, new))


def apply_venue(paper, venue, today):
    """Copy of `paper` with a confirmed venue, keeping the old status in its history."""
    paper = dict(paper)
    source = venue.pop("source", None)
    paper["history"] = [*paper.get("history", []),
                        {"date": today, "from": paper["status"], "to": venue["status"], "venue": venue["venue_short"], "year": venue["year"]}]
    paper.update(venue)
    if source and source not in paper["verified_by"]:
        paper["verified_by"] = [*paper["verified_by"], source]
    return paper


def new_entry(paper, subcategories, venue, today):
    authors = [a for a in paper["authors"] if a.strip(" :")]
    entry = {"id": "arxiv-" + paper["arxiv"].replace("/", "-").lower(), "title": paper["title"], "authors": authors[:25],
             "date": paper["date"], "added_on": today,
             "status": "preprint", "venue": "arXiv", "venue_short": "arXiv", "year": paper["date"].year,
             "subcategories": subcategories, "contribution": summary_sentence(paper["abstract"]), "quoted": True,
             "paper_url": f"https://arxiv.org/abs/{paper['arxiv']}", "arxiv": paper["arxiv"],
             "verified_by": [f"https://arxiv.org/abs/{paper['arxiv']}"]}
    if len(authors) > 25:
        entry["et_al"] = True
    if code_link(paper):
        entry["code_url"] = code_link(paper)
    if venue:
        venue = dict(venue)
        source = venue.pop("source", None)
        entry.update(venue)
        if source:
            entry["verified_by"].append(source)
    return entry


# --- the weekly run --------------------------------------------------------

RANK = {"preprint": 0, "technical_report": 0, "workshop": 1, "accepted": 2, "peer_reviewed": 3}


def find_updates(papers, venues, today, warnings):
    """Preprints and accepted papers whose venue can now be confirmed."""
    waiting = [p for p in papers if p.get("arxiv") and RANK[p["status"]] in (0, 2)]
    notes, updates = arxiv_by_id([p["arxiv"] for p in waiting]), []
    for paper in waiting:
        venue = None
        try:
            venue = venue_from_openalex(search_openalex(paper["title"]), paper["title"], venues)
        except SourceError as error:
            warnings.append(f"Could not check the venue of {paper['title']}: {error}")
        if not venue and paper["arxiv"] in notes:
            venue = venue_from_comment(notes[paper["arxiv"]]["comment"], venues)
        if venue and RANK[venue["status"]] > RANK[paper["status"]]:
            updates.append(apply_venue(paper, venue, today))
    return updates


def is_known(paper, papers, ignore):
    if paper["arxiv"] in ignore or any(str(p.get("arxiv")) == paper["arxiv"] for p in papers):
        return True
    title = normalize_title(paper["title"])
    return any(title in map(normalize_title, [p["title"], *p.get("aliases", [])]) for p in papers)


def choose(candidates, topic_of, settings, weeks):
    """Papers up to the limit of each topic: accepted papers first, then the newest."""
    def limit(topic):
        main = topic in settings["main_topics"]
        return weeks * settings["max_new_per_main_topic" if main else "max_new_per_topic"]
    ranked = sorted(candidates, key=lambda c: (c["venue"] is not None and c["venue"]["status"] != "workshop",
                                               c["paper"]["date"], c["paper"]["arxiv"]), reverse=True)
    counts, chosen, rest = {}, [], []
    for item in ranked:
        topic = topic_of[item["subcategories"][0]]
        counts[topic] = counts.get(topic, 0) + 1
        (chosen if counts[topic] <= limit(topic) else rest).append(item)
    return chosen, rest


def discover(db, settings, today, days=None):
    papers, warnings = db["papers"], []
    if days is None:
        newest = max(p["added_on"] for p in papers)
        days = min((today - newest).days + settings["overlap_days"], settings["max_window_days"])
    start = today - datetime.timedelta(days=days)
    topic_of = {sub: c["id"] for c in db["taxonomy"] for sub in c["subcategories"]}

    found = {}
    for category in db["taxonomy"]:
        phrases = [w for sub in category["subcategories"] for w in settings["phrases"].get(sub, [])]
        if phrases:
            results = search_arxiv(phrases, settings["arxiv_categories"], start, today)
            print(f"{category['title']}: {len(results)} matches on arXiv", flush=True)
            found.update((paper["arxiv"], paper) for paper in results)

    candidates, titles = [], set()
    for paper in found.values():
        venue = venue_from_comment(paper["comment"], settings["venues"])
        subs = classify(paper, settings, bool(venue))
        title = normalize_title(paper["title"])
        if subs and title not in titles and not is_known(paper, papers, settings["ignore"]):
            titles.add(title)
            candidates.append({"paper": paper, "venue": venue, "subcategories": subs})
    chosen, rest = choose(candidates, topic_of, settings, weeks=max(1, math.ceil(days / 7)))

    new = []
    for item in chosen:
        venue = item["venue"]
        try:
            title = item["paper"]["title"]
            venue = venue_from_openalex(search_openalex(title), title, settings["venues"]) or venue
        except SourceError as error:
            warnings.append(f"Could not check the venue of {item['paper']['title']}: {error}")
        new.append(new_entry(item["paper"], item["subcategories"], venue, today))
    return {"start": start, "end": today, "new": new, "skipped": [c["paper"] for c in rest],
            "updated": find_updates(papers, settings["venues"], today, warnings), "warnings": warnings}


def report(result):
    """Text for the pull request."""
    from .render import cell
    def items(papers):
        return [f"- [{cell(p['title'])}](https://arxiv.org/abs/{p['arxiv']})" for p in papers]
    lines = [f"Search of arXiv from {result['start']} to {result['end']}: {len(result['new'])} new papers and "
             f"{len(result['updated'])} status changes.", "",
             "**Before you merge**", "",
             "- Check that each paper fits its topic. Topics are assigned by keyword.",
             "- \"Accepted\" comes from the authors' own arXiv note. \"Peer reviewed\" comes from a proceedings record in OpenAlex.",
             "- Summaries are quoted from the abstracts. You can replace them with your own words and remove `quoted: true`.",
             "- To reject a paper for good, delete its entry and add its arXiv id to `ignore` in `config/discovery.yaml`.", ""]
    if result["new"]:
        lines += ["**New papers**", "", *items(result["new"]), ""]
    if result["updated"]:
        lines += ["**Status changes**", ""]
        lines += [f"- {cell(p['title'])}: now {cell(p['venue_short'])} {p['year']}" for p in result["updated"]] + [""]
    if result["warnings"]:
        lines += ["**Could not be checked**", "", *(f"- {cell(w)}" for w in result["warnings"][:20]), ""]
    if result["skipped"]:
        lines += [f"<details>\n<summary>{len(result['skipped'])} more matches, not added because of the limit per topic</summary>\n",
                  *items(result["skipped"][:150]), "\n</details>", ""]
    return "\n".join(lines)


def run(days=None, report_path=None, today=None):
    db, settings = load_all(), load("config/discovery.yaml")
    try:
        result = discover(db, settings, today or datetime.datetime.now(datetime.timezone.utc).date(), days)
    except SourceError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if result["new"] or result["updated"]:
        path = ROOT / "data/papers.yaml"
        path.write_text(edit_database(path.read_text(encoding="utf-8"), result["updated"], result["new"]), encoding="utf-8")
    if report_path:
        with open(report_path, "w", encoding="utf-8") as file:
            file.write(report(result))
    print(f"{len(result['new'])} new, {len(result['updated'])} updated, {len(result['skipped'])} over the limit, "
          f"{len(result['warnings'])} warnings")
    return 0
