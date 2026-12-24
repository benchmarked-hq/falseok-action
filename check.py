"""falseok-action: check saved pages, saved API answers, live URLs and a dataset; write the job summary; fail the job
when too many answers are not real content. Settings come from the action's inputs as INPUT_* environment variables."""
import glob
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

import falseok

BLOCKS = {"challenge", "captcha", "rate_limited", "soft_block", "login_wall", "consent_wall"}
CATEGORIES = {"challenge", "captcha", "rate_limited", "login_wall", "consent_wall", "soft_block", "soft_404"}
MAX_BYTES = 5 * 1024 * 1024
UA = f"falseok-action/{falseok.__version__} (+https://github.com/benchmarked-hq/falseok-action)"


def inp(name, default=""):
    return os.environ.get("INPUT_" + name.upper().replace("-", "_"), default).strip()


def lines(name):
    out = []
    for line in inp(name).splitlines():
        for part in (line.split(",") if name in ("allow",) else [line]):
            part = part.strip()
            if part and not part.startswith("#"):
                out.append(part)
    return out


def files(patterns):
    seen, out = set(), []
    for pattern in patterns:
        matched = sorted(glob.glob(pattern, recursive=True))
        if not matched and not glob.has_magic(pattern):
            fail_input(f"file not found: {pattern}")
        for path in matched:
            if os.path.isfile(path) and path not in seen:
                seen.add(path)
                out.append(path)
    return out


def fail_input(message):
    print(f"::error title=falseok::{message}")
    sys.exit(2)


def escape(text):
    return str(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def prop(text):
    return escape(text).replace(":", "%3A").replace(",", "%2C")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            return res.status, dict(res.headers.items()), res.geturl(), res.read(MAX_BYTES)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()) if e.headers else {}, e.geturl() or url, e.read(MAX_BYTES)


def looks_json(headers, body):
    kind = next((v for k, v in headers.items() if k.lower() == "content-type"), "")
    if "json" in kind.lower():
        return True
    if "html" in kind.lower() or "xml" in kind.lower():
        return False
    return body.lstrip()[:1] in (b"{", b"[")


def main():
    pages, apis, urls = files(lines("pages")), files(lines("api")), lines("urls")
    data, baseline = inp("data"), inp("data-baseline")
    if not (pages or apis or urls or data):
        fail_input("nothing to check: give pages, api, urls or data (a pattern that matched no file counts as nothing)")

    expect = lines("expect") or None
    allow = lines("allow")
    for name in allow:
        if name not in CATEGORIES:
            fail_input(f"allow: unknown category {name!r}; use one of {', '.join(sorted(CATEGORIES))}")
    fail_on = inp("fail-on", "any").lower()
    if fail_on not in ("any", "blocks", "none"):
        fail_input("fail-on must be any, blocks or none")
    try:
        max_bad = float(inp("max-bad", "0") or 0)
    except ValueError:
        fail_input("max-bad must be a number from 0 to 1, e.g. 0.05")

    page_opts = {"expect": expect, "allow_categories": allow or None}
    api_opts = {"expect": expect, "empty_is_error": inp("empty-is-error", "false").lower() == "true"}

    results = []   # (what, kind, result dict)
    for path in pages:
        with open(path, "rb") as f:
            results.append((path, "page", falseok.check_page(f.read(), **page_opts).to_dict()))
    for path in apis:
        with open(path, "rb") as f:
            results.append((path, "api", falseok.check_api(f.read(), **api_opts).to_dict()))
    for url in urls:
        if not url.startswith(("http://", "https://")):
            fail_input(f"urls: {url!r} must start with http:// or https://")
        try:
            status, headers, final, body = fetch(url)
        except Exception as e:   # DNS, timeout, TLS: the address gave no answer at all
            results.append((url, "url", {"verdict": "http_error", "action": "retry", "confidence": "high",
                                         "reason": f"no answer: {e}", "title": ""}))
            continue
        if looks_json(headers, body):
            r = falseok.check_api(body, status=status, headers=headers, url=url, final_url=final, **api_opts)
        else:
            r = falseok.check_page(body, status=status, headers=headers, url=url, final_url=final, **page_opts)
        results.append((url, "url", r.to_dict()))

    def failing(verdict):
        if verdict == "ok" or fail_on == "none":
            return False
        return verdict in BLOCKS if fail_on == "blocks" else True

    counts = {}
    for _, _, r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    bad = [(what, kind, r) for what, kind, r in results if failing(r["verdict"])]
    share = len(bad) / len(results) if results else 0.0
    pages_failed = bool(results) and len(bad) > 0 and share > max_bad

    for what, kind, r in bad:
        msg = escape(f"{r['verdict']} ({r.get('confidence')} confidence, next: {r.get('action')}): {r.get('reason', '')}")
        level = "error" if pages_failed else "warning"
        where = f" file={prop(what)}," if kind != "url" else " "
        print(f"::{level}{where}title={prop('falseok: ' + r['verdict'])}::{escape(what) + ' ' if kind == 'url' else ''}{msg}")

    data_report, data_failed = None, False
    if data:
        cmd = [sys.executable, "-m", "falseok", "data", data, "--json"]
        if baseline:
            cmd += ["--vs", baseline]
        if inp("max-drop"):
            cmd += ["--max-drop", inp("max-drop")]
        run = subprocess.run(cmd, capture_output=True, text=True)
        try:
            data_report = json.loads(run.stdout)
        except ValueError:
            fail_input(f"data check could not run: {(run.stderr or run.stdout).strip()[-500:]}")
        if "results" in data_report:  # falseok 0.9 and later: one envelope for every check
            if not data_report["results"]:
                fail_input("data check could not run: " + "; ".join(e["error"] for e in data_report["errors"]))
            data_report = data_report["results"][0]
        data_failed = not data_report.get("ok", False) and fail_on != "none"
        for issue in data_report.get("issues", []):
            level = "error" if data_failed else "warning"
            print(f"::{level} file={prop(data)},title={prop('falseok: ' + str(issue.get('kind')))}::{escape(issue.get('message', ''))}")

    summary = ["## falseok", ""]
    if results:
        summary.append(f"**{len(results) - sum(1 for _, _, r in results if r['verdict'] != 'ok')} of {len(results)}** "
                       "answers are real content.")
        summary.append("")
        summary.append("| verdict | count |")
        summary.append("|---|---|")
        for verdict, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
            summary.append(f"| `{verdict}` | {n} |")
        not_ok = [(what, r) for what, _, r in results if r["verdict"] != "ok"]
        if not_ok:
            summary += ["", "<details><summary>Not real content</summary>", "",
                        "| what | verdict | confidence | next | why |", "|---|---|---|---|---|"]
            for what, r in not_ok[:200]:
                why = str(r.get("reason", "")).replace("|", "\\|")[:160]
                summary.append(f"| `{what}` | `{r['verdict']}` | {r.get('confidence')} | `{r.get('action')}` | {why} |")
            if len(not_ok) > 200:
                summary.append(f"| ... {len(not_ok) - 200} more | | | | |")
            summary += ["", "</details>"]
    if data_report is not None:
        before = data_report.get("rows_before")
        state = "ok" if data_report.get("ok") else "PROBLEM"
        summary += ["", f"**Dataset `{data}`: {state}**, {data_report.get('rows')} rows"
                    + (f" (before: {before})" if before is not None else "")]
        for issue in data_report.get("issues", []):
            summary.append(f"- `{issue.get('kind')}`: {issue.get('message')}")
    summary += ["", "Checked with [falseok](https://github.com/benchmarked-hq/falseok)."]

    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(summary) + "\n")
    else:
        print("\n".join(summary))

    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(f"checked={len(results)}\n")
            f.write(f"bad={len(bad)}\n")
            f.write(f"verdicts={json.dumps(counts, sort_keys=True)}\n")
            f.write(f"data-ok={'true' if data_report is None or data_report.get('ok') else 'false'}\n")

    if pages_failed:
        print(f"falseok: {len(bad)} of {len(results)} answers are not real content (allowed share: {max_bad:g})")
    if pages_failed or data_failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
