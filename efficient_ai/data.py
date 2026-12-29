"""Load the YAML database."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load(path, root=ROOT):
    return yaml.safe_load((Path(root) / path).read_text(encoding="utf-8"))


def load_all(root=ROOT):
    return {
        "config": load("config/site.yaml", root),
        "taxonomy": load("data/taxonomy.yaml", root),
        "papers": load("data/papers.yaml", root),
        "labs": load("data/labs.yaml", root),
        "discovery": load("config/discovery.yaml", root),
    }


def newest_first(papers):
    """Latest first public release first; ties are broken by title."""
    by_title = sorted(papers, key=lambda p: p["title"].lower())
    return sorted(by_title, key=lambda p: p["date"], reverse=True)


def in_subcategories(papers, subcategories):
    wanted = set(subcategories)
    return [p for p in papers if wanted & set(p["subcategories"])]
