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
