<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/benchmarked-hq/falseok/main/assets/hero-dark.svg">
    <img src="https://raw.githubusercontent.com/benchmarked-hq/falseok/main/assets/hero-light.svg" alt="falseok: catch the 200 OK that isn't" width="880">
  </picture>
</p>

# falseok scraper check

**Your scraper didn't fail. It succeeded at saving a captcha. Now CI says so.**

A GitHub Action that fails the build when a scraper starts saving block pages, captchas, login walls, "not found"
pages or empty shells that came back `200 OK`, or when today's dataset quietly lost rows or fields. It runs
[falseok](https://github.com/benchmarked-hq/falseok) on the runner: no account, no key, nothing sent anywhere.

```yaml
- uses: benchmarked-hq/falseok-action@v1
  with:
    pages: output/**/*.html
```

## Examples

Check what the scraper saved, allow a little noise, and compare the dataset with the last good one:

```yaml
- uses: benchmarked-hq/falseok-action@v1
  with:
    pages: output/pages/**/*.html
    api: output/api/*.json
    expect: |
      Add to cart
    max-bad: 0.05
    data: output/products.jsonl
    data-baseline: baseline/products.jsonl
```

A nightly smoke test of the addresses you scrape (one plain GET each from the runner, no browser):

```yaml
on:
  schedule:
    - cron: "0 6 * * *"
jobs:
  targets:
    runs-on: ubuntu-latest
    steps:
      - uses: benchmarked-hq/falseok-action@v1
        with:
          urls: |
            https://example.com/products/1
            https://example.com/api/products?page=1
          fail-on: blocks
```

Report only, never fail, and use the counts in a later step:

```yaml
- uses: benchmarked-hq/falseok-action@v1
  id: falseok
  with:
    pages: output/**/*.html
    fail-on: none
- run: echo 'verdicts: ${{ steps.falseok.outputs.verdicts }}'
```

## Inputs

| input | default | what |
|---|---|---|
| `pages` | | saved HTML pages, one glob per line |
| `api` | | saved JSON API answers, one glob per line |
| `urls` | | addresses to fetch once and check, one per line |
| `expect` | | texts a good page holds, one per line (any one is enough); without them an ok-looking page is `missing_content` |
| `allow` | | categories you accept, e.g. `login_wall` when you scrape behind a login |
| `empty-is-error` | `false` | an empty JSON answer (`[]`, `{"data": []}`) fails instead of passing with low confidence |
| `fail-on` | `any` | `any` verdict but `ok`, only `blocks` (challenge, captcha, rate_limited, soft_block, login_wall, consent_wall), or `none` |
| `max-bad` | `0` | share of failing answers allowed, 0 to 1 |
| `data` | | a dataset (`.json`, `.jsonl`, `.csv`) checked for silent breakage |
| `data-baseline` | | the last good dataset to compare `data` against |
| `max-drop` | `0.2` | row loss allowed against the baseline |
| `falseok-version` | `0.7.0` | the falseok version installed from PyPI |

## Outputs

| output | what |
|---|---|
| `checked` | how many pages, answers and addresses were checked |
| `bad` | how many failed under `fail-on` |
| `verdicts` | count per verdict as JSON, e.g. `{"captcha": 2, "ok": 48}` |
| `data-ok` | `true` when the dataset check passed or was not asked for |

Every failing file gets an annotation on the pull request, and the job summary lists each answer that is not real
content with its verdict, confidence, the next step (`retry`, `backoff`, `render_js`, `stop`, `drop`) and why.
What every verdict means: [falseok docs](https://github.com/benchmarked-hq/falseok/blob/main/docs/verdicts.md).

## What it does not do

It recognises blocks; it never tries to get around them. A page that needs JavaScript to show anything is
`empty_shell` with the next step `render_js`. Runner addresses belong to a data centre, so `urls` may see blocks your
own scraper does not: for a verdict on what your scraper got, check the files it saved.
Limits of the detection: [limits](https://github.com/benchmarked-hq/falseok/blob/main/docs/limits.md).

## Also

- Python and JavaScript library and command line: [falseok](https://github.com/benchmarked-hq/falseok)
- For AI agents: [falseok-mcp](https://github.com/benchmarked-hq/falseok-mcp), an MCP server with the same checks.

MIT licence. Made by [Benchmarked](https://benchmarked.website).
