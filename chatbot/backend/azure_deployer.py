# backend/azure_deployer.py
import os
import json
import time
import requests
from urllib.parse import urlparse
from dotenv import load_dotenv
import argparse

load_dotenv()

# Requirements: requests, python-dotenv
# Environment variables expected:
#   AZURE_DEVOPS_PAT         - Personal Access Token for Azure DevOps (required)
#   AZURE_SUBSCRIPTION_ID    - Subscription ID to build resource IDs (optional but recommended)

API_VERSION = "7.1-preview.1"  # used for some endpoints; pushes/refs use 6.0 below for stability


def parse_devops_repo_url(repo_url: str):
    """Parse an Azure DevOps repo URL like:
    https://dev.azure.com/{organization}/{project}/_git/{repo}

    Returns (org, project, repo)
    """
    parsed = urlparse(repo_url)
    if 'dev.azure.com' not in parsed.netloc:
        raise ValueError("Only dev.azure.com urls are supported")

    parts = parsed.path.strip('/').split('/')
    # Expect: [organization, project, "_git", repo]
    if len(parts) >= 4 and parts[2].lower() == '_git':
        org = parts[0]
        project = parts[1]
        repo = parts[3]
        return org, project, repo
    raise ValueError("Repo URL format not recognised. Expected: https://dev.azure.com/{org}/{project}/_git/{repo}")


def get_repo_id(org: str, project: str, repo_name: str, pat: str):
    url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo_name}?api-version={API_VERSION}"
    resp = requests.get(url, auth=("", pat))
    resp.raise_for_status()
    return resp.json()['id']


def get_branch_object_id(org: str, project: str, repo_id: str, branch: str, pat: str):
    """
    Return the objectId (commit id) of the given branch head, or None if not found.
    branch: name without refs/heads/, e.g. 'main'
    """
    list_url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo_id}/refs?filter=heads/{branch}&api-version=6.0"
    resp = requests.get(list_url, auth=("", pat), headers={"Accept": "application/json"})
    try:
        resp.raise_for_status()
    except Exception:
        raise RuntimeError(f"Failed to query refs for branch '{branch}': {resp.status_code} {resp.text}")
    data = resp.json()
    if data.get("count", 0) > 0:
        for r in data.get("value", []):
            if r.get("name", "").endswith(f"/{branch}"):
                return r.get("objectId")
    return None


def create_branch_with_commit(org: str, project: str, repo_id: str, new_branch: str, path: str, file_content: str, commit_message: str, pat: str, base_branch: str = "main"):
    """
    Create a new branch (based on base_branch) and add a file in a single push.
    - new_branch: name without refs/heads/, e.g. 'feature/add-alert'
    - path: repository path where file will be created, e.g. '/alerts/alert.tf'
    - file_content: raw file content
    - base_branch: existing branch to base the new branch on (default 'main').
    """
    pushes_url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo_id}/pushes?api-version=6.0"

    # Determine base commit object id
    base_commit = get_branch_object_id(org, project, repo_id, base_branch, pat)
    if not base_commit:
        # try master as fallback
        if base_branch != "master":
            base_commit = get_branch_object_id(org, project, repo_id, "master", pat)
        if not base_commit:
            raise RuntimeError(f"Could not determine base commit for branch '{base_branch}' or 'master'. Ensure these branches exist and PAT has read access.")

    ref_name = f"refs/heads/{new_branch}"
    payload = {
        "refUpdates": [
            {
                "name": ref_name,
                # Use the commit id of the base branch to create a new branch from it
                "oldObjectId": base_commit
            }
        ],
        "commits": [
            {
                "comment": commit_message,
                "changes": [
                    {
                        "changeType": "add",
                        "item": {"path": path},
                        "newContent": {"content": file_content, "contentType": "rawtext"}
                    }
                ]
            }
        ]
    }

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    resp = requests.post(pushes_url, auth=("", pat), json=payload, headers=headers)
    if resp.status_code >= 400:
        # Provide helpful debug info on failure
        raise RuntimeError(f"Push failed: {resp.status_code} {resp.text}")
    return resp.json()


def create_pull_request(org: str, project: str, repo_id: str, source_branch: str, target_branch: str, title: str, description: str, pat: str):
    pr_url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo_id}/pullrequests?api-version={API_VERSION}"
    payload = {
        "sourceRefName": f"refs/heads/{source_branch}",
        "targetRefName": f"refs/heads/{target_branch}",
        "title": title,
        "description": description,
        "reviewers": []
    }
    resp = requests.post(pr_url, auth=("", pat), json=payload)
    resp.raise_for_status()
    return resp.json()


def build_tf_content(subscription_id: str, resource_group: str, app_insights_name: str, threshold: int = 100):
    """Return the terraform file content using the provided values."""
    scopes = f"[\"/subscriptions/{subscription_id}/resourceGroups/{resource_group}/providers/Microsoft.Insights/components/{app_insights_name}\"]"

    tf = f'''terraform {{
  required_providers {{
    azurerm = {{
      source  = "azurerm"
      version = "4.40.0"
    }}
  }}
}}
provider "azurerm" {{
  features {{}}
}}
resource "azurerm_monitor_scheduled_query_rules_alert_v2" "res-0" {{
  auto_mitigation_enabled           = false
  description                       = ""
  display_name                      = "critical failure occured"
  enabled                           = true
  evaluation_frequency              = "PT5M"
  location                          = "westeurope"
  mute_actions_after_alert_duration = ""
  name                              = "critical failure occured"
  query_time_range_override         = "P2D"
  resource_group_name               = "{resource_group}"
  scopes                            = {scopes}
  severity                          = 1
  skip_query_validation             = false
  tags                              = {{}}
  target_resource_types             = ["Microsoft.Insights/components"]
  window_duration                   = "PT5M"
  workspace_alerts_storage_enabled  = false
  action {{
    action_groups     = ["/subscriptions/{subscription_id}/resourceGroups/{resource_group}/providers/microsoft.insights/actionGroups/4xx5xxsmartdetect"]
    custom_properties = {{}}
  }}
  criteria {{
    metric_measure_column   = "AggregatedValue"
    operator                = "GreaterThan"
    query                   = "requests\\n| extend status = toint(resultCode)\\n| where status >= 400 and status < 500\\n| where timestamp >= ago(30m)\\n| summarize AggregatedValue = count(), TimeGenerated = max(timestamp)\\n\\n"
    resource_id_column      = ""
    threshold               = {threshold}
    time_aggregation_method = "Average"
    failing_periods {{
      minimum_failing_periods_to_trigger_alert = 1
      number_of_evaluation_periods             = 1
    }}
  }}
}}
'''
    return tf


def deploy_terraform(repo_url: str,
                     resource_group: str,
                     app_insights_name: str,
                     new_branch: str = None,
                     file_path: str = "/alerts/ai-smartalerts.tf",
                     pr_title: str = None,
                     target_branch_candidates=None,
                     threshold: int = 100):
    """
    Create a branch in the Azure DevOps repo, add the terraform file, and create a PR.

    Parameters:
      - repo_url: full dev.azure.com URL to the repo.
      - resource_group: resource group name to put in the TF file
      - app_insights_name: application insights resource name to put in the TF file
      - new_branch: branch name to create (defaults to feature/alert-<timestamp>)
      - file_path: path inside repo where the tf file will be placed (must start with '/')
      - pr_title: title for the PR (defaults to a generated title)
      - target_branch_candidates: list of branch names to attempt as target (defaults to ['main','master'])

    Returns dict with keys: push_response, pr_response
    """
    if target_branch_candidates is None:
        target_branch_candidates = ["main", "master"]

    pat = os.getenv("AZURE_DEVOPS_PAT")
    if not pat:
        raise RuntimeError("AZURE_DEVOPS_PAT environment variable is required (your Azure DevOps PAT)")

    subscription_id = os.getenv("AZURE_SUBSCRIPTION_ID", "<SUBSCRIPTION_ID_PLACEHOLDER>")

    org, project, repo_name = parse_devops_repo_url(repo_url)
    print(f"Parsed repo -> org={org}, project={project}, repo={repo_name}")

    repo_id = get_repo_id(org, project, repo_name, pat)
    print(f"Repository id: {repo_id}")

    if new_branch is None:
        timestamp = int(time.time())
        new_branch = f"feature/ai-alert-{timestamp}"

    if pr_title is None:
        pr_title = f"Add scheduled alert for {app_insights_name} (auto)"

    tf_content = build_tf_content(subscription_id, resource_group, app_insights_name, threshold=threshold)

    # Create push (branch + commit) based on main/master
    print(f"Creating branch '{new_branch}' (from 'main'/'master') and committing file at '{file_path}'...")
    push_resp = create_branch_with_commit(org, project, repo_id, new_branch, file_path, tf_content, "Add scheduled query alert Terraform", pat, base_branch="main")
    print("Push response OK")

    # Determine target branch
    target_branch = None
    for candidate in target_branch_candidates:
        list_url = f"https://dev.azure.com/{org}/{project}/_apis/git/repositories/{repo_id}/refs?filter=heads/{candidate}&api-version=6.0"
        r = requests.get(list_url, auth=("", pat))
        if r.status_code == 200 and r.json().get('count', 0) > 0:
            target_branch = candidate
            break

    if target_branch is None:
        target_branch = target_branch_candidates[0]
        print(f"Warning: target branch candidates not found explicitly; defaulting to {target_branch}")

    print(f"Creating pull request from {new_branch} -> {target_branch}...")
    pr_resp = create_pull_request(org, project, repo_id, new_branch, target_branch, pr_title, f"Automated PR to add scheduled alert for {app_insights_name}", pat)
    print("PR created")

    return {"push": push_resp, "pr": pr_resp}


if __name__ == '__main__':


    parser = argparse.ArgumentParser(description='Create a branch, add terraform alert, and open a PR in Azure DevOps')
    parser.add_argument('--repo-url', required=True, help='Azure DevOps repo URL (eg https://dev.azure.com/org/project/_git/Repo)')
    parser.add_argument('--resource-group', required=True, help='Resource group name to use in the terraform file')
    parser.add_argument('--app-insights', required=True, help='Application Insights resource name to use in the terraform file')
    parser.add_argument('--branch', required=False, help='Branch name to create (default: feature/alert-<timestamp>)')
    parser.add_argument('--file-path', default='/alerts/ai-smart-alert.tf', help='Path inside repo to place the tf file')
    parser.add_argument('--pr-title', default=None, help='Pull request title')
    parser.add_argument('--threshold', type=int, default=100, help='Threshold to set in the TF file')

    args = parser.parse_args()

    result = deploy_terraform(args.repo_url, args.resource_group, args.app_insights, new_branch=args.branch, file_path=args.file_path, pr_title=args.pr_title, threshold=args.threshold)
    print(json.dumps({
        'push': {'url': result['push'].get('url')},
        'pr': {'pullRequestId': result['pr'].get('pullRequestId'), 'url': result['pr'].get('url')}
    }, indent=2))
