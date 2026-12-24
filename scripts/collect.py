#!/usr/bin/env python3
"""Collect public GitHub activity for one user and write data/stats.json.

Standard library only. Reads GITHUB_TOKEN (any token that can read public data)
and GH_USER from the environment. Commit details are cached in
data/commits-cache.json so each commit is fetched only once.
"""

import datetime as dt
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.github.com"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE_FILE = DATA / "commits-cache.json"
STATS_FILE = DATA / "stats.json"

# Language by file extension. Prose, data and config files are left out,
# like GitHub's own language statistics.
EXTENSIONS = {
    ".rs": "Rust", ".py": "Python", ".c": "C", ".h": "C",
    ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hh": "C++", ".hpp": "C++", ".hxx": "C++", ".inc": "C++",
    ".mm": "Objective-C++", ".m": "Objective-C",
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin",
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".mts": "TypeScript", ".tsx": "TypeScript",
    ".svelte": "Svelte", ".vue": "Vue", ".astro": "Astro",
    ".html": "HTML", ".htm": "HTML", ".css": "CSS", ".scss": "SCSS",
    ".cs": "C#", ".go": "Go", ".lua": "Lua", ".swift": "Swift", ".dart": "Dart", ".zig": "Zig",
    ".rb": "Ruby", ".php": "PHP", ".nix": "Nix",
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".fish": "Shell",
    ".ps1": "PowerShell", ".bat": "Batchfile", ".cmd": "Batchfile",
    ".gn": "GN", ".gni": "GN", ".cmake": "CMake",
    ".glsl": "GLSL", ".hlsl": "HLSL", ".shader": "ShaderLab",
}
FILENAMES = {"Dockerfile": "Dockerfile", "Makefile": "Makefile", "CMakeLists.txt": "CMake"}
SKIP_PATH = re.compile(r"(^|/)(third_party|vendor|node_modules|dist|build/out)/")
PACKAGE = re.compile(r"\.(apk|zip|tar\.gz|rpm|deb)$")
RELEASE_VERSION = re.compile(r"^v?(\d+(?:\.\d+)+)")
INNER_FILE = re.compile(r"^diff --git a/(\S+) b/(\S+)")


def language_of(path):
    name = path.rsplit("/", 1)[-1]
    if name in FILENAMES:
        return FILENAMES[name]
    if SKIP_PATH.search(path):
        return None
    dot = name.rfind(".")
    return EXTENSIONS.get(name[dot:].lower()) if dot > 0 else None


class GitHub:
    def __init__(self, token):
        self.token = token
        self.calls = 0

    def request(self, url, body=None):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-stats",
        }
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers)
        self.calls += 1
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp), resp.headers.get("Link", "")
        except urllib.error.HTTPError as err:
            if err.code in (404, 409, 451):  # repo gone, empty or blocked: skip it
                return None, ""
            raise

    def graphql(self, query, **variables):
        result, _ = self.request(f"{API}/graphql", {"query": query, "variables": variables})
        if result.get("errors"):
            sys.exit(f"GraphQL error: {result['errors']}")
        return result["data"]

    def paginate(self, url):
        while url:
            page, link = self.request(url)
            if page is None:
                return
            yield page
            match = re.search(r'<([^>]+)>;\s*rel="next"', link)
            url = match.group(1) if match else None


def parse_time(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def fetch_profile(gh, login):
    data = gh.graphql(
        """query($login: String!) {
          user(login: $login) {
            createdAt
            repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC) {
              nodes { nameWithOwner isFork isPrivate primaryLanguage { name } }
            }
            repositoriesContributedTo(first: 100, contributionTypes: [COMMIT, PULL_REQUEST],
                                      includeUserRepositories: false) {
              nodes { nameWithOwner isPrivate primaryLanguage { name } }
            }
          }
        }""",
        login=login,
    )["user"]
    items = {}
    for kind in ("pullRequests", "issues"):
        cursor, nodes = None, []
        while True:
            page = gh.graphql(
                """query($login: String!, $cursor: String) {
                  user(login: $login) {
                    %s(first: 100, after: $cursor) {
                      pageInfo { hasNextPage endCursor }
                      nodes { createdAt %s repository { nameWithOwner isPrivate } }
                    }
                  }
                }""" % (kind, "merged" if kind == "pullRequests" else ""),
                login=login, cursor=cursor,
            )["user"][kind]
            nodes += [n for n in page["nodes"] if not n["repository"]["isPrivate"]]
            if not page["pageInfo"]["hasNextPage"]:
                break
            cursor = page["pageInfo"]["endCursor"]
        items[kind] = nodes
    return data, items["pullRequests"], items["issues"]


def commit_languages(gh, repo, sha, fallback):
    """Lines added per language in one commit.

    For patch files (a fork that carries patches, like Kromite), the lines added
    inside each inner diff are attributed to the inner file's language. GitHub
    omits very large diffs: those are ignored, unless nothing else is known about
    the commit, in which case the repository's main language is used.
    """
    langs = {}
    omitted = 0

    def add(lang, n):
        if lang and n:
            langs[lang] = langs.get(lang, 0) + n

    for page in gh.paginate(f"{API}/repos/{repo}/commits/{sha}?per_page=100"):
        for f in page.get("files", []):
            path = f["filename"]
            if path.endswith((".patch", ".diff")):
                patch = f.get("patch")
                if patch is None:
                    omitted += f.get("additions", 0)
                    continue
                inner = None
                for line in patch.splitlines():
                    if not line.startswith("+"):
                        continue
                    body = line[1:]
                    m = INNER_FILE.match(body)
                    if m:
                        inner = language_of(m.group(2))
                    elif body.startswith("+") and not body.startswith("+++"):
                        add(inner, 1)
            else:
                add(language_of(path), f.get("additions", 0))
    if not langs:
        add(fallback, omitted)
    return langs


def fetch_project(gh, repo):
    info, _ = gh.request(f"{API}/repos/{repo}")
    if info is None:
        return None
    releases = [r for page in gh.paginate(f"{API}/repos/{repo}/releases?per_page=100")
                for r in page if not r["draft"] and not r["prerelease"]]
    if not releases:
        return None
    latest = max(releases, key=lambda r: r["published_at"])
    version = RELEASE_VERSION.match(latest["tag_name"])
    return {
        "repo": repo,
        "stars": info["stargazers_count"],
        "version": version.group(1) if version else latest["tag_name"],
        "released_at": latest["published_at"],
        "releases": len(releases),
        "downloads": sum(a["download_count"] for r in releases for a in r["assets"]
                         if PACKAGE.search(a["name"])),
    }


def main():
    token = os.environ.get("GITHUB_TOKEN")
    login = os.environ.get("GH_USER")
    if not token or not login:
        sys.exit("GITHUB_TOKEN and GH_USER must be set")
    gh = GitHub(token)
    user, prs, issues = fetch_profile(gh, login)
    profile_repo = f"{login}/{login}".lower()

    repos = {}  # nameWithOwner -> {"fork": bool, "language": str | None}
    for node in user["repositories"]["nodes"] + user["repositoriesContributedTo"]["nodes"]:
        if not node or node["isPrivate"] or node["nameWithOwner"].lower() == profile_repo:
            continue
        repos[node["nameWithOwner"]] = {
            "fork": node.get("isFork", False),
            "language": (node.get("primaryLanguage") or {}).get("name"),
        }
    for pr in prs:
        repos.setdefault(pr["repository"]["nameWithOwner"], {"fork": False, "language": None})

    cache = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
    commits = {}  # sha -> {"repo", "date"}
    # Upstream repositories first, so a commit present in both a fork and its
    # parent is credited to the parent.
    for repo in sorted(repos, key=lambda r: (repos[r]["fork"], r.lower())):
        url = f"{API}/repos/{repo}/commits?author={login}&per_page=100"
        for page in gh.paginate(url):
            for c in page:
                if len(c.get("parents", [])) > 1 or c["sha"] in commits:
                    continue  # merge commits carry other people's changes
                commits[c["sha"]] = {"repo": repo, "date": c["commit"]["author"]["date"]}

    for sha, info in commits.items():
        if sha not in cache:
            cache[sha] = commit_languages(gh, info["repo"], sha, repos[info["repo"]]["language"])
        info["languages"] = cache[sha]
    cache = {sha: cache[sha] for sha in commits}  # forget commits that disappeared

    stats = {
        "login": login,
        "created_at": user["createdAt"],
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "kromite": fetch_project(gh, f"{login}/kromite"),
        "commits": sorted(commits.values(), key=lambda c: c["date"]),
        "pull_requests": sorted(
            ({"repo": p["repository"]["nameWithOwner"], "date": p["createdAt"], "merged": p["merged"]} for p in prs),
            key=lambda p: p["date"]),
        "issues": sorted(
            ({"repo": i["repository"]["nameWithOwner"], "date": i["createdAt"]} for i in issues),
            key=lambda i: i["date"]),
    }
    DATA.mkdir(exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n")
    STATS_FILE.write_text(json.dumps(stats, indent=1) + "\n")
    print(f"{len(commits)} commits, {len(prs)} pull requests, {len(issues)} issues "
          f"in {len(repos)} repositories ({gh.calls} API calls)")


if __name__ == "__main__":
    main()
