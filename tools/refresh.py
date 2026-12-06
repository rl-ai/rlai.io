"""Refresh the Posts and GitHub sections of index.html from public sources (stdlib only).

  python3 tools/refresh.py [index.html]

Write-ups: the latest posts from the Substack RSS feed. GitHub: the rl-ai organisation's public repositories,
minus the site repos. Each list is written between its <!-- name:start --> / <!-- name:end --> markers; the rest
of the page is left alone. Prints "changed" when the page was rewritten, so the workflow knows to commit.
"""
import datetime, email.utils, html, json, os, re, sys, urllib.request

FEED = "https://rlailabs.substack.com/feed"
ORG = "rl-ai"
SKIP = {"rl-ai", "rl-ai.github.io", "rlai.io"}
UA = {"User-Agent": "rlai-site-refresh"}


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode()


def posts(n=3):
    out = []
    for it in re.findall(r"<item>(.*?)</item>", get(FEED), re.S)[:n]:
        def f(tag):
            m = re.search(rf"<{tag}>(.*?)</{tag}>", it, re.S)
            return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1))).strip() if m else ""
        d = email.utils.parsedate_to_datetime(f("pubDate"))
        img = re.search(r'<enclosure[^>]*url="([^"]+)"', it)
        cover = (f'        <img class="cover" src="{html.escape(html.unescape(img.group(1)))}" alt="" loading="lazy">\n'
                 if img else "")
        out.append(
            f'      <a class="card post" href="{html.escape(f("link"))}">\n{cover}'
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


def api(path):
    hdr = dict(UA, Accept="application/vnd.github+json")
    if os.environ.get("GITHUB_TOKEN"):
        hdr["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request("https://api.github.com/" + path, headers=hdr)
    return json.loads(urllib.request.urlopen(req, timeout=30).read().decode())


def calendar():
    """GitHub's own contribution calendar for the account: its grid, levels, month labels and hover text, without
    GitHub's tracking attributes (the raw fragment is ~220 KB)."""
    t = get(f"https://github.com/users/{ORG}/contributions")
    total = re.sub(r"\s+", " ", re.search(r'id="js-contribution-activity-description"[^>]*>(.*?)</h2>', t, re.S).group(1)).strip()
    tips = {k: html.unescape(v).strip() for k, v in re.findall(r'<tool-tip[^>]*for="([^"]+)"[^>]*>(.*?)</tool-tip>', t, re.S)}
    table = re.search(r"<table[^>]*ContributionCalendar-grid.*?</table>", t, re.S).group(0)
    head = re.search(r"<thead>(.*?)</thead>", table, re.S).group(1)
    months = re.findall(r'<td[^>]*colspan="(\d+)"[^>]*>.*?<span aria-hidden="true"[^>]*>(\w+)</span>', head, re.S)
    out = ['      <div class="scroll"><table role="grid" aria-label="Contribution calendar">',
           '        <thead><tr><td></td>' + "".join(f'<td colspan="{c}">{m}</td>' for c, m in months) + "</tr></thead><tbody>"]
    for i, row in enumerate(re.findall(r"<tr[^>]*>(.*?)</tr>", re.search(r"<tbody>(.*?)</tbody>", table, re.S).group(1), re.S)):
        label = ["", "Mon", "", "Wed", "", "Fri", ""][i] if i < 7 else ""
        cells = []
        for attrs in re.findall(r"<td([^>]*ContributionCalendar-day[^>]*)>", row):
            a = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
            tip = tips.get(a.get("id", ""), a.get("data-date", ""))
            cells.append(f'<td class="ContributionCalendar-day" data-date="{a.get("data-date", "")}" '
                         f'data-level="{a.get("data-level", "0")}" title="{html.escape(tip)}"></td>')
        out.append(f"        <tr><td>{label}</td>{''.join(cells)}</tr>")
    out.append("      </tbody></table></div>")
    out.append(f'      <div class="total"><a href="https://github.com/{ORG}">{html.escape(total)}</a></div>')
    return "\n".join(out)


def _day(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%b %-d, %Y")


def prs(n=30):
    items = api(f"search/issues?q=author:{ORG}+type:pr+is:public&sort=created&order=desc&per_page={n}")["items"]
    out = []
    for p in items:
        repo = "/".join(p["repository_url"].split("/")[-2:])
        merged = (p.get("pull_request") or {}).get("merged_at")
        state = "merged" if merged else p["state"]
        out.append(f'          <li><a href="{html.escape(p["html_url"])}"><span class="m"><span class="tag">{state}</span>'
                   f'{html.escape(repo)} #{p["number"]} · {_day(p["created_at"])}</span><br>'
                   f'<span class="t">{html.escape(p["title"])}</span></a></li>')
    return "\n".join(out) or '          <li class="empty">No public pull requests yet.</li>'


def releases():
    """Releases from every public repo; a repo with tags but no releases lists its tags."""
    rows = []
    for r in api(f"users/{ORG}/repos?type=owner&per_page=100"):
        if r["name"] in SKIP or r.get("archived") or r.get("fork"):
            continue
        rel = api(f"repos/{r['full_name']}/releases?per_page=20")
        if rel:
            for x in rel:
                rows.append((x["published_at"] or x["created_at"], r["name"], x.get("name") or x["tag_name"], x["html_url"], "release"))
        else:
            for tg in api(f"repos/{r['full_name']}/tags?per_page=20"):
                c = api(f"repos/{r['full_name']}/commits/{tg['commit']['sha']}")
                rows.append((c["commit"]["committer"]["date"], r["name"], tg["name"],
                             f"https://github.com/{r['full_name']}/releases/tag/{tg['name']}", "tag"))
    rows.sort(reverse=True)
    out = [f'          <li><a href="{html.escape(u)}"><span class="m"><span class="tag">{kind}</span>{html.escape(repo)} · '
           f'{_day(d)}</span><br><span class="t">{html.escape(name)}</span></a></li>' for d, repo, name, u, kind in rows]
    return "\n".join(out) or '          <li class="empty">No releases yet.</li>'


def fill(page, name, block):
    pat = re.compile(rf"<!-- {name}:start -->.*?<!-- {name}:end -->", re.S)
    assert pat.search(page), f"markers for {name} not found"
    return pat.sub(lambda m: f"<!-- {name}:start -->\n{block}\n      <!-- {name}:end -->", page)


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "index.html"
    page = open(path).read()
    new = page
    for name, fn in (("posts", posts), ("repos", repos), ("calendar", calendar), ("prs", prs), ("releases", releases)):
        new = fill(new, name, fn())
    if new != page:
        open(path, "w").write(new)
        print("changed")


if __name__ == "__main__":
    main()
