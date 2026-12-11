import json
import os
import urllib.request
import urllib.error
from html import escape

USERNAME = os.environ.get("GITHUB_USERNAME", "nedainst")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT_PATH = os.environ.get("OUT_PATH", os.path.join("assets", "stats.svg"))

GRAY_PALETTE = ["#ffffff", "#d4d4d8", "#a1a1aa", "#71717a", "#52525b"]


def api_get(url: str):
    headers = {"User-Agent": "nedainst-stats-generator", "Accept": "application/vnd.github+json"}
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def graphql_query(query: str, variables: dict):
    headers = {
        "User-Agent": "nedainst-stats-generator",
        "Authorization": f"Bearer {TOKEN}",
        "Content-Type": "application/json",
    }
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request("https://api.github.com/graphql", data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_stats():
    user = api_get(f"https://api.github.com/users/{USERNAME}")
    repos = api_get(f"https://api.github.com/users/{USERNAME}/repos?per_page=100&type=owner")

    stars = sum(r.get("stargazers_count", 0) for r in repos)
    public_repos = user.get("public_repos", len(repos))

    commits = 0
    prs = 0
    issues = 0
    lang_bytes = {}

    if TOKEN:
        query = """
        query($login: String!) {
          user(login: $login) {
            contributionsCollection {
              totalCommitContributions
              totalPullRequestContributions
              totalIssueContributions
              restrictedContributionsCount
            }
            repositories(first: 100, ownerAffiliations: OWNER, isFork: false) {
              nodes {
                languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
                  edges {
                    size
                    node { name }
                  }
                }
              }
            }
          }
        }
        """
        try:
            gql = graphql_query(query, {"login": USERNAME})
            u = gql.get("data", {}).get("user", {})
            cc = u.get("contributionsCollection", {})
            commits = cc.get("totalCommitContributions", 0) + cc.get("restrictedContributionsCount", 0)
            prs = cc.get("totalPullRequestContributions", 0)
            issues = cc.get("totalIssueContributions", 0)
            for repo in u.get("repositories", {}).get("nodes", []):
                for edge in repo.get("languages", {}).get("edges", []):
                    name = edge["node"]["name"]
                    lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
        except Exception:
            pass

    if not lang_bytes:
        # Fallback to REST API repo language breakdown
        for r in repos:
            if r.get("fork"):
                continue
            langs_url = r.get("languages_url")
            if langs_url:
                try:
                    repo_langs = api_get(langs_url)
                    for name, size in repo_langs.items():
                        lang_bytes[name] = lang_bytes.get(name, 0) + size
                except Exception:
                    lang = r.get("language")
                    if lang:
                        lang_bytes[lang] = lang_bytes.get(lang, 0) + 1

    if commits == 0:
        try:
            res = api_get(f"https://api.github.com/search/commits?q=author:{USERNAME}")
            commits = res.get("total_count", 0)
        except Exception:
            commits = 0

    total_bytes = sum(lang_bytes.values()) or 1
    sorted_langs = sorted(lang_bytes.items(), key=lambda x: x[1], reverse=True)[:5]
    top_langs = [(name, (size / total_bytes) * 100.0) for name, size in sorted_langs]

    return {
        "stars": stars,
        "commits": commits,
        "prs": prs,
        "issues": issues,
        "repos": public_repos,
        "top_langs": top_langs,
    }


def render_svg(data: dict) -> str:
    # Build segmented language bar (width = 340)
    bar_width = 340.0
    bar_segments = []
    x_cursor = 0.0
    for idx, (name, pct) in enumerate(data["top_langs"]):
        seg_w = (pct / 100.0) * bar_width
        if idx == len(data["top_langs"]) - 1:
            seg_w = max(0.0, bar_width - x_cursor)
        color = GRAY_PALETTE[idx % len(GRAY_PALETTE)]
        bar_segments.append(
            f'<rect x="{x_cursor:.2f}" y="0" width="{seg_w:.2f}" height="10" fill="{color}" />'
        )
        x_cursor += seg_w

    if not bar_segments:
        bar_segments.append(f'<rect x="0" y="0" width="{bar_width}" height="10" fill="#27272a" />')

    # Language legend rows
    lang_rows = []
    for idx, (name, pct) in enumerate(data["top_langs"]):
        y = idx * 24
        color = GRAY_PALETTE[idx % len(GRAY_PALETTE)]
        lang_rows.append(
            f'<g transform="translate(0, {y})">'
            f'<circle cx="5" cy="-4" r="4" fill="{color}" />'
            f'<text x="18" y="0" class="mono label">{escape(name)}</text>'
            f'<text x="340" y="0" text-anchor="end" class="mono val">{pct:.1f}%</text>'
            f'</g>'
        )

    stat_items = [
        ("Total Stars", data["stars"]),
        ("Total Commits", data["commits"]),
        ("Total PRs", data["prs"]),
        ("Total Issues", data["issues"]),
        ("Public Repos", data["repos"]),
    ]

    stat_rows = []
    for idx, (label, val) in enumerate(stat_items):
        y = idx * 28
        stat_rows.append(
            f'<g transform="translate(0, {y})">'
            f'<text x="0" y="0" class="mono label">{escape(label)}</text>'
            f'<text x="320" y="0" text-anchor="end" class="mono num">{val}</text>'
            f'</g>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 230" width="820" height="230" role="img" aria-label="{escape(USERNAME)} monochrome stats">
  <defs>
    <clipPath id="bar-clip">
      <rect x="0" y="0" width="340" height="10" rx="5" />
    </clipPath>
    <style>
      .mono {{
        font-family: 'JetBrains Mono', 'Fira Code', 'Cascadia Code', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      }}
      .hdr {{ font-size: 12px; fill: #71717a; font-weight: 700; letter-spacing: 1.4px; }}
      .label {{ font-size: 13px; fill: #a1a1aa; }}
      .num {{ font-size: 13.5px; fill: #ffffff; font-weight: 700; }}
      .val {{ font-size: 12.5px; fill: #d4d4d8; font-weight: 600; }}
    </style>
  </defs>

  <rect x="1" y="1" width="818" height="228" rx="12" fill="#09090b" stroke="#27272a" stroke-width="1.5" />

  <!-- Left: GitHub Stats -->
  <g transform="translate(36, 40)">
    <text x="0" y="0" class="mono hdr">GITHUB STATS</text>
    <line x1="0" y1="12" x2="320" y2="12" stroke="#18181b" stroke-width="1" />
    <g transform="translate(0, 42)">
      {"".join(stat_rows)}
    </g>
  </g>

  <!-- Center Divider -->
  <line x1="400" y1="28" x2="400" y2="202" stroke="#27272a" stroke-width="1" />

  <!-- Right: Top Languages -->
  <g transform="translate(444, 40)">
    <text x="0" y="0" class="mono hdr">TOP LANGUAGES</text>
    <g transform="translate(0, 20)" clip-path="url(#bar-clip)">
      {"".join(bar_segments)}
    </g>
    <g transform="translate(0, 56)">
      {"".join(lang_rows)}
    </g>
  </g>
</svg>
"""


def main():
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    data = fetch_stats()
    svg = render_svg(data)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        f.write(svg)
    print(f"Generated {OUT_PATH}: {data}")


if __name__ == "__main__":
    main()
