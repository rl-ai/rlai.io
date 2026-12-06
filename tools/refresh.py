"""Refresh the Write-ups and GitHub sections of index.html from public sources (stdlib only).

  python3 tools/refresh.py [index.html]

Write-ups: the latest posts from the Substack RSS feed. GitHub: the rl-ai organisation's public repositories,
minus the site repos. Each list is written between its <!-- name:start --> / <!-- name:end --> markers; the rest
of the page is left alone. Prints "changed" when the page was rewritten, so the workflow knows to commit.
"""
import email.utils, html, json, re, sys, urllib.request

FEED = "https://rlailabs.substack.com/feed"
ORG = "rl-ai"
SKIP = {"rl-ai", "rl-ai.github.io", "rlai.io"}
UA = {"User-Agent": "rlai-site-refresh"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode()


def posts(n=4):
    out = []
    for it in re.findall(r"<item>(.*?)</item>", get(FEED), re.S)[:n]:
        def f(tag):
            m = re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S)
            return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))).strip() if m else ""
        d = email.utils.parsedate_to_datetime(f("pubDate"))
        out.append(
            f'      <a class="card" href="{html.escape(f("link"))}">\n'
            f'        <span class="meta">{d.strftime("%b %-d, %Y")}</span>\n'
            f'        <span class="title">{html.escape(f("title"))}</span>\n'
            f'        <span class="desc">{html.escape(f("description"))}</span>\n'
            f'      </a>')
    return "\n".join(out)


def repos():
    rs = json.loads(get(f"https://api.github.com/users/{ORG}/repos?type=owner&per_page=100&sort=pushed"))
    out = []
    for r in rs:
        if r["name"] in SKIP or r.get("archived") or r.get("fork"):
            continue
        desc = (r.get("description") or "").split(". ")[0].rstrip(".")
        meta = " · ".join(x for x in (r.get("language"), r.get("license") and r["license"].get("spdx_id")) if x)
        out.append(
            f'      <a class="card" href="{html.escape(r["html_url"])}">\n'
            f'        <span class="meta">{html.escape(meta)}</span>\n'
            f'        <span class="title">{html.escape(r["name"])}</span>\n'
            f'        <span class="desc">{html.escape(desc)}</span>\n'
            f'      </a>')
    return "\n".join(out)


def fill(page, name, block):
    pat = re.compile(rf"<!-- {name}:start -->.*?<!-- {name}:end -->", re.S)
    assert pat.search(page), f"markers for {name} not found"
    return pat.sub(lambda m: f"<!-- {name}:start -->\n{block}\n      <!-- {name}:end -->", page)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "index.html"
    page = open(path).read()
    new = fill(fill(page, "posts", posts()), "repos", repos())
    if new != page:
        open(path, "w").write(new)
        print("changed")


if __name__ == "__main__":
    main()
