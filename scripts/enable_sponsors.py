"""Enable sponsorships once per new Kokf repository using the default funding link."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys

ACCOUNT = 164725671
# The original automation started when Kokf/.github was created.
START = "2026-12-13T11:33:15Z"
STATE = "repos/Kokf/.github/actions/variables/SPONSOR_HANDLED"
LINK = {"platform": "BUY_ME_A_COFFEE", "url": "https://buymeacoffee.com/Kokf"}

LIST = """
query($after: String) {
  viewer {
    login databaseId
    repositories(first:100, after:$after, ownerAffiliations:[OWNER],
                 orderBy:{field:CREATED_AT, direction:DESC}) {
      nodes {
        id createdAt owner{login} viewerPermission isArchived isDisabled
        hasSponsorshipsEnabled fundingLinks{platform url}
      }
      pageInfo {hasNextPage endCursor}
    }
  }
}"""
ENABLE = """
mutation($id: ID!) {
  updateRepository(input:{repositoryId:$id,hasSponsorshipsEnabled:true}) {
    repository {id hasSponsorshipsEnabled}
  }
}"""


def api(endpoint, *args):
    # Never write private repository names or API responses to public Actions logs.
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", endpoint, *args],
        capture_output=True, text=True, timeout=40, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"GitHub API request failed at {endpoint}. Check SPONSOR_TOKEN and access.")
    return json.loads(result.stdout) if result.stdout.strip() else None


def graphql(query, **fields):
    args = ["-f", "query=" + query]
    for key, value in fields.items():
        args.extend(["-f", key + "=" + value])
    response = api("graphql", *args)
    if response.get("errors"):
        raise RuntimeError("GitHub GraphQL returned errors.")
    return response["data"]


def repositories():
    params = {}
    while True:
        viewer = graphql(LIST, **params)["viewer"]
        if viewer["databaseId"] != ACCOUNT or viewer["login"] != "Kokf":
            raise RuntimeError("Unexpected GitHub account.")
        repos = viewer["repositories"]
        for repo in repos["nodes"]:
            if repo["createdAt"] < START:
                return
            yield repo
        if not repos["pageInfo"]["hasNextPage"]:
            return
        params["after"] = repos["pageInfo"]["endCursor"]


def enable(repo_id):
    updated = graphql(ENABLE, id=repo_id)["updateRepository"]["repository"]
    if updated["id"] != repo_id or not updated["hasSponsorshipsEnabled"]:
        raise RuntimeError("GitHub did not confirm the update.")


def marker(repo_id):
    digest = hashlib.sha256(repo_id.encode()).digest()[:16]
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def load_state():
    # Missing or damaged history must not undo previous manual opt-outs.
    values = json.loads(api(STATE)["value"])
    if not isinstance(values, list) or not values or not all(
        isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{22}", key) for key in values
    ):
        raise RuntimeError("SPONSOR_HANDLED history is invalid.")
    return set(values)


def sync():
    done = load_state()
    changes = failures = 0
    for repo in repositories():
        key = marker(repo["id"])
        if (key in done or repo["owner"]["login"] != "Kokf"
                or repo["isArchived"] or repo["isDisabled"]
                or repo["viewerPermission"] != "ADMIN"):
            continue
        if not repo["hasSponsorshipsEnabled"]:
            # GitHub may take time to propagate the default funding link.
            if repo["fundingLinks"] != [LINK]:
                continue
            try:
                enable(repo["id"])
            except (RuntimeError, subprocess.TimeoutExpired):
                failures += 1
                continue
            changes += 1
        # Preserve later manual changes, including on already-enabled repositories.
        done.add(key)
        history = json.dumps(sorted(done), separators=(",", ":"))
        api(STATE, "-X", "PATCH", "-f", "value=" + history)
    print(f"Enabled: {changes}. Retry pending: {failures}.")
    return int(failures != 0)


if __name__ == "__main__":
    if not os.getenv("GH_TOKEN"):
        sys.exit("Missing SPONSOR_TOKEN in the sponsor-automation environment.")
    sys.exit(sync())
