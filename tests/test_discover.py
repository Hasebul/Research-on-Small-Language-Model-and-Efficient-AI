import copy
import datetime

import pytest
import yaml

from efficient_ai import discover as d
from efficient_ai.data import ROOT, load_all
from efficient_ai.render import build_files, cell
from efficient_ai.validate import check_all, check_nothing_removed

TODAY = datetime.date(2027, 1, 4)


def atom(*papers):
    entries = "".join(f"""<entry><id>http://arxiv.org/abs/{p['id']}v2</id><title>{p['title']}</title>
        <published>{p.get('date', '2027-01-02')}T00:00:00Z</published>
        <summary>{p.get('abstract', 'LLM caches cost memory. We propose a fix. It works.')}</summary>
        <arxiv:comment>{p.get('comment', '')}</arxiv:comment>
        <author><name>Ada Example</name></author></entry>""" for p in papers)
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">{entries}</feed>').encode()


@pytest.fixture
def db():
    return copy.deepcopy(load_all())


@pytest.fixture
def venues(db):
    return db["discovery"]["venues"]


@pytest.fixture
def offline(monkeypatch):
    """Serve canned arXiv results and no OpenAlex records."""
    def setup(papers, works=None):
        monkeypatch.setattr(d.time, "sleep", lambda seconds: None)
        monkeypatch.setattr(d, "fetch", lambda url, attempts=6: atom(*papers) if "id_list" not in url else atom())
        monkeypatch.setattr(d, "search_openalex", lambda title: works or [])
    return setup


@pytest.mark.parametrize("comment,expected", [
    ("Accepted at NeurIPS 2026. 31 pages", ("accepted", "NeurIPS", 2026)),
    ("ICML 2026. Code: https://github.com/a/b", ("accepted", "ICML", 2026)),
    ("Accepted to AAAI'27", ("accepted", "AAAI", 2027)),
    ("Accepted at AAAI-27", ("accepted", "AAAI", 2027)),
    ("The 40th Conference on Neural Information Processing Systems (NeurIPS 2026)", None),
    ("Accepted to EMNLP 2026 as Findings", ("accepted", "EMNLP Findings", 2026)),
    ("Accepted at the NeurIPS 2026 Workshop on ML for Systems", ("workshop", "NeurIPS Workshop", 2026)),
    ("Submitted to ICLR 2027", None),
    ("Under review at EMNLP 2026", None),
    ("9 pages, 5 figures", None),
    ("Extended version of our ICLR 2026 paper", None),
])
def test_venue_from_comment(comment, expected, venues):
    venue = d.venue_from_comment(comment, venues)
    assert (venue and (venue["status"], venue["venue_short"], venue["year"])) == expected


def work(**changes):
    return {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/x", "title": "A KV Cache Method",
            "type": "conference-paper", "publication_year": 2026, "biblio": {"first_page": "1", "last_page": "9"},
            "primary_location": {"raw_source_name": "Proceedings of the 43rd International Conference on Machine Learning"}, **changes}


def test_venue_from_openalex_needs_same_title_and_known_venue(venues):
    found = d.venue_from_openalex([work()], "A KV-Cache Method", venues)
    assert (found["status"], found["venue_short"], found["pages"], found["doi"]) == ("peer_reviewed", "ICML", "1-9", "10.1/x")
    assert d.venue_from_openalex([work()], "Another KV Cache Method", venues) is None
    assert d.venue_from_openalex([work(type="preprint")], "A KV Cache Method", venues) is None
    for source in ("Journal of Something", "ICML 2026 Workshop, International Conference on Machine Learning", None):
        assert d.venue_from_openalex([work(primary_location={"raw_source_name": source})], "A KV Cache Method", venues) is None


def test_classify(db):
    settings = db["discovery"]
    context = " This makes LLM inference faster and saves memory."
    paper = {"title": "Fast KV-Cache Eviction", "abstract": context}
    assert d.classify(paper, settings, False)[0] == "kv-eviction"
    aside = {"title": "Something else", "abstract": "Speculative decoding helps. Speculative decoding is fast." + context}
    assert d.classify(aside, settings, False) == []
    assert d.classify(aside, settings, True) == ["speculative-decoding"]
    assert d.classify({"title": "Exploration of moerdijk", "abstract": context}, settings, True) == []


def test_other_fields_that_only_use_a_method_are_left_out(db):
    climate = {"title": "State Space Models for Climate", "abstract": "We forecast rain with a state space model at low cost and memory."}
    unrelated = {"title": "LoRA Reveals Training Recipes", "abstract": "Images from diffusion models reveal their training."}
    assert d.classify(climate, db["discovery"], True) == []
    assert d.classify(unrelated, db["discovery"], True) == []


def test_summary_is_copied_from_the_abstract():
    abstract = "Memory is short. We propose X, a cache. X is 2x faster."
    assert d.summary_sentence(abstract) == "We propose X, a cache."
    assert d.summary_sentence("Only one sentence") == "Only one sentence"


def test_full_run_adds_new_papers_and_skips_known_ones(db, offline):
    offline([
        {"id": "2701.00001", "title": "New KV Cache Compression", "comment": "Accepted at ICLR 2027"},
        {"id": "2312.00752", "title": "Mamba again"},
        {"id": "2701.00002", "title": "FlashAttention-4: Algorithm and Kernel Pipelining Co-Design for Asymmetric Hardware Scaling"},
        {"id": "2701.00003", "title": "Ignored KV Cache Compression"},
        {"id": "2701.00004", "title": "Unrelated work"},
    ])
    db["discovery"]["ignore"] = ["2701.00003"]
    result = d.discover(db, db["discovery"], TODAY)
    assert [p["arxiv"] for p in result["new"]] == ["2701.00001"]
    paper = result["new"][0]
    assert (paper["status"], paper["venue_short"], paper["added_on"]) == ("accepted", "ICLR", TODAY)
    assert result["updated"] == []

    before = (ROOT / "data/papers.yaml").read_text(encoding="utf-8")
    after = d.edit_database(before, result["updated"], result["new"])
    assert after.startswith(before)
    db["papers"] = yaml.safe_load(after)
    assert check_all(db) == [] and check_nothing_removed(before, db["papers"]) == []
    files = build_files(db)
    assert "New KV Cache Compression" in files["docs/digests/2027-01-04.md"]
    assert "2027-01-04.md" in files["docs/digests/README.md"]
    assert 'From the abstract: "We propose a fix."' in files["README.md"]


def test_limit_per_topic_prefers_accepted_papers(db, offline):
    papers = [{"id": f"2701.0000{n}", "title": f"KV Cache Compression {n}"} for n in range(6)]
    papers.append({"id": "2701.00009", "title": "KV Cache Compression 9", "date": "2027-01-01", "comment": "Accepted at ICLR 2027"})
    offline(papers)
    db["discovery"]["max_new_per_main_topic"] = 2
    result = d.discover(db, db["discovery"], TODAY, days=7)
    assert [p["arxiv"] for p in result["new"]] == ["2701.00009", "2701.00005"]
    assert len(result["skipped"]) == 5


def test_search_window_reaches_back_to_the_last_update(db, offline):
    offline([])
    for paper in db["papers"]:
        paper["added_on"] = datetime.date(2026, 12, 22)
    assert d.discover(db, db["discovery"], TODAY)["start"] == datetime.date(2026, 12, 19)


def test_published_preprint_is_updated_in_place(db, offline):
    before = (ROOT / "data/papers.yaml").read_text(encoding="utf-8")
    papers = {p["id"]: p for p in db["papers"]}
    offline([], [work(title=papers["flashattention-4"]["title"])])
    [updated] = d.find_updates([papers["flashattention-4"]], db["discovery"]["venues"], TODAY, [])
    db["papers"] = yaml.safe_load(d.edit_database(before, [updated], []))
    changed = {p["id"]: p for p in db["papers"]}
    assert len(changed) == len(papers)
    assert changed["flashattention-4"]["status"] == "peer_reviewed"
    assert changed["flashattention-4"]["efficiency"] == papers["flashattention-4"]["efficiency"]
    assert {k: v for k, v in changed.items() if k != "flashattention-4"} == {k: v for k, v in papers.items() if k != "flashattention-4"}
    assert check_all(db) == []
    assert "preprint to peer reviewed, ICML 2026" in build_files(db)["docs/digests/2027-01-04.md"]


def test_every_entry_survives_rewriting(db):
    for paper in db["papers"]:
        assert yaml.safe_load(d.to_yaml(paper)) == [paper]


def test_arxiv_error_page_is_not_an_empty_result():
    with pytest.raises(d.SourceError):
        d.parse_arxiv(b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors</id></entry></feed>')


def test_outside_text_cannot_add_links_html_or_mentions():
    text = cell("<b>x</b> [a](http://b) @someone | y")
    assert "<" not in text and "@" not in text and "\\[a\\]" in text and "\\|" in text
