import copy
import datetime
import re

import pytest
import yaml

from efficient_ai.data import load_all, newest_first
from efficient_ai.render import bibtex, build_files, efficiency_text, paper_list
from efficient_ai.validate import check_all, check_nothing_removed, check_papers


@pytest.fixture
def db():
    return copy.deepcopy(load_all())


def make_papers(db, count):
    papers = []
    for n in range(count):
        paper = copy.deepcopy(db["papers"][0])
        paper.update(id=f"p{n}", title=f"Title {n:02d}", date=datetime.date(2024, 1, 1) + datetime.timedelta(days=n))
        papers.append(paper)
    return papers


def test_database_is_valid(db):
    assert check_all(db) == []


def test_newest_first(db):
    assert [p["id"] for p in newest_first(make_papers(db, 3))] == ["p2", "p1", "p0"]


def test_ten_visible_and_the_rest_behind_read_more(db):
    text = paper_list(make_papers(db, 13), 10, "bib.md")
    shown, hidden = text.split("<details>")
    assert re.findall(r"Title \d\d", shown) == [f"Title {n:02d}" for n in range(12, 2, -1)]
    assert re.findall(r"Title \d\d", hidden) == ["Title 02", "Title 01", "Title 00"]
    assert "Read more: 3 older papers" in hidden


def test_no_read_more_at_exactly_ten(db):
    assert "<details>" not in paper_list(make_papers(db, 10), 10, "bib.md")


def test_removing_a_paper_is_rejected(db):
    old = yaml.safe_dump(db["papers"])
    assert check_nothing_removed(old, db["papers"]) == []
    removed = db["papers"].pop()
    assert removed["id"] in check_nothing_removed(old, db["papers"])[0]


@pytest.mark.parametrize("field,value,message", [
    ("title", "MAMBA linear-time sequence modeling with selective state spaces!", "same title"),
    ("arxiv", "2312.00752", "same arXiv id"),
    ("id", "mamba", "same id"),
])
def test_duplicates_are_rejected(db, field, value, message):
    db["papers"][1][field] = value
    assert any(message in e for e in check_papers(db["papers"], db["taxonomy"]))


@pytest.mark.parametrize("change,message", [
    ({"status": "published"}, "unknown status"),
    ({"subcategories": ["nope"]}, "unknown subcategory"),
    ({"verified_by": []}, "missing verified_by"),
    ({"paper_url": "http://example.com"}, "not a valid https URL"),
    ({"date": "2024"}, "must be a YYYY-MM-DD date"),
    ({"related": ["nope"]}, "is not another entry"),
    ({"efficiency": [{"claim": "2x"}]}, "missing baseline, source"),
])
def test_bad_entries_are_rejected(db, change, message):
    db["papers"][0].update(change)
    assert any(message in e for e in check_papers(db["papers"], db["taxonomy"]))


def test_bibtex_kinds(db):
    papers = {p["id"]: p for p in db["papers"]}
    assert bibtex(papers["mamba"]).startswith("@inproceedings{mamba,")
    assert "journal = {Nature}" in bibtex(papers["deepseek-r1"])
    assert " and others}" in bibtex(papers["deepseek-r1"])
    assert bibtex(papers["qwen2.5-vl"]).startswith("@misc{qwen2-5-vl,")
    assert "pages = {4909--4922}" in bibtex(papers["slm-news-summarization"])


def test_table_cells_escape_pipes(db):
    paper = make_papers(db, 1)[0]
    paper["title"] = "A | B"
    paper["efficiency"][0]["claim"] = "2x | 3x"
    assert "A \\| B" in paper_list([paper], 10, "bib.md")
    assert "2x \\| 3x" in efficiency_text(paper)


def test_unstated_baseline_is_labelled(db):
    paper = make_papers(db, 1)[0]
    paper["efficiency"] = [{"claim": "2x", "baseline": "Not stated", "source": "https://example.com"}]
    assert "baseline not stated in the abstract" in efficiency_text(paper)


def test_internal_links_resolve(db):
    files = build_files(db)
    static = {"LICENSE", "CONTRIBUTING.md"}
    for name, text in files.items():
        if not name.endswith(".md"):
            continue
        folder = name.split("/")[:-1]
        for target in re.findall(r"\]\((?!https?://|#)([^)#]+)", text):
            parts = list(folder)
            for part in target.split("/"):
                parts.pop() if part == ".." else parts.append(part)
            assert "/".join(parts) in set(files) | static, f"{name} links to {target}"
