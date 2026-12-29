# Contributing

The pages are generated from YAML, so edit the data and rebuild. Do not edit `README.md`, `papers.bib` or the files in `docs/` by hand.

## Set up

Python 3.10 or newer is enough. No GPU or paid API is needed.

```bash
pip install -r requirements.txt
```

## Add or correct a paper

1. Edit `data/papers.yaml`. The comment at the top explains the fields, and `data/taxonomy.yaml` lists the subcategory ids.
2. Run `python -m efficient_ai build` to check the data and regenerate the pages.
3. Run `python -m pytest`, then open a pull request that includes the regenerated files.

## Rules for entries

- Check the title, authors and venue against the paper's official page, and list that page in `verified_by`.
- Leave out anything you could not verify. Do not guess a venue, code link or result.
- An efficiency claim needs its baseline and source. If the source does not name a baseline, write `Not stated`. Add the model, hardware and conditions when the source states them.
- When a preprint is published, update its existing entry. Do not add a second one.
- Do not remove papers. The checks fail if one disappears. If a paper is retracted, say so in its `contribution`.

## Add a lab

Edit `data/labs.yaml` and link the official page that states the affiliation.

## Change what the main page shows

`config/site.yaml` sets the topics on the main page, their order, and how many papers show before "Read more".

## The weekly update

`.github/workflows/weekly-update.yml` runs every Monday at 13:00 UTC and can be started by hand from the Actions tab. It searches arXiv, checks venues in OpenAlex, and opens a pull request with new papers, status changes and a digest. Nothing is merged automatically. It uses no paid service.

- **One-time setup:** under Settings > Actions > General, turn on "Allow GitHub Actions to create and approve pull requests".
- **Review:** topics are assigned by keyword and summaries are quoted from abstracts, so check both. GitHub does not run the Checks workflow on pull requests opened this way. The update runs the same checks itself before it opens one.
- **An open update blocks the next one:** merge or close it first. Later runs search from the newest paper in the database, so no week is lost, up to 60 days.
- **To reject a paper:** delete its entry from the pull request and add its arXiv id to `ignore` in `config/discovery.yaml`. The search phrases, venues and limits are in the same file.

To try it locally, run `python -m efficient_ai discover --days 7 --report report.md`. This edits `data/papers.yaml`. arXiv limits request rates, so it can take several minutes.
