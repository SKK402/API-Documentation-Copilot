import os
import sys
import httpx
import json
from dotenv import load_dotenv

load_dotenv()
load_dotenv(os.path.join(os.path.dirname(__file__), "..", "backend", ".env"))
token = os.getenv("GITHUB_TOKEN")
headers = {
    "Authorization": f"Bearer {token}",
    "Accept": "application/vnd.github.v3+json",
}
client = httpx.Client(headers=headers, timeout=15)

query = """
query {
  repository(owner: "SKK402", name: "API-Documentation-Copilot") {
    pr1: pullRequest(number: 1) {
      number
      mergeStateStatus
      commits(last: 1) {
        nodes {
          commit {
            oid
            statusCheckRollup {
              state
              contexts(first: 5) {
                nodes {
                  __typename
                  ... on StatusContext {
                    context
                    state
                  }
                  ... on CheckRun {
                    name
                    conclusion
                  }
                }
              }
            }
          }
        }
      }
    }
    pr2: pullRequest(number: 2) {
      number
      mergeStateStatus
      commits(last: 1) {
        nodes {
          commit {
            oid
            statusCheckRollup {
              state
              contexts(first: 5) {
                nodes {
                  __typename
                  ... on StatusContext {
                    context
                    state
                  }
                  ... on CheckRun {
                    name
                    conclusion
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""
r = client.post("https://api.github.com/graphql", json={"query": query})
data = r.json().get("data", {}).get("repository", {})
print("PR 1 Rollup:")
print(json.dumps(data.get("pr1"), indent=2))
print("\nPR 2 Rollup:")
print(json.dumps(data.get("pr2"), indent=2))
