import os
import re
from dotenv import load_dotenv
from langchain_openai import AzureChatOpenAI
from azure.identity import ClientSecretCredential
from azure.mgmt.resource import ResourceManagementClient
from .entity_extraction import extract_entities
from .intent_classifier import classify_intent

# import the deployer function you already added
from .azure_deployer import deploy_terraform

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))

# ---------- helper: fallback entity parsing from raw user text ----------
RE_DEVOPS = re.compile(r"(https?://dev\.azure\.com/[^\"]+/_git/[^\s'\"<>]+)", re.IGNORECASE)
RE_APPINSIGHTS = re.compile(r"(?:app\s?insights|application insights|appinsights)[\s:'\"]*([A-Za-z0-9\-\_]+)", re.IGNORECASE)
RE_RG = re.compile(r"(?:resource group|rg)[\s:'\"]*([A-Za-z0-9\-\_]+)", re.IGNORECASE)
RE_SUB = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")
RE_BRANCH = re.compile(r"\bbranch\s+([A-Za-z0-9\-\_\/]+)", re.IGNORECASE)
RE_PR_TITLE = re.compile(r"(?:pr title|pr_title|pr-title|title)\s*[:=]?\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)
RE_THRESHOLD = re.compile(r"threshold\s*[:=]\s*(\d+)", re.IGNORECASE)
RE_CLI_REPO = re.compile(r"--repo-url\s+[\"']?([^\"'\s]+)[\"']?", re.IGNORECASE)
RE_CLI_APP = re.compile(r"--app-insights\s+[\"']?([^\"'\s]+)[\"']?", re.IGNORECASE)

def parse_entities_from_message(message: str) -> dict:
    """Extract common entities from free text (fallback when extractor misses them)."""
    out = {}
    if not message:
        return out

    m = RE_DEVOPS.search(message)
    if m:
        out["repo_url"] = m.group(1).strip()

    m = RE_CLI_REPO.search(message)
    if m:
        out["repo_url"] = m.group(1).strip()

    m = RE_APPINSIGHTS.search(message)
    if m and m.group(1):
        out["app_insights_name"] = m.group(1).strip()

    m = RE_CLI_APP.search(message)
    if m:
        out["app_insights_name"] = m.group(1).strip()

    m = RE_RG.search(message)
    if m and m.group(1):
        out["resource_group_name"] = m.group(1).strip()

    m = RE_SUB.search(message)
    if m:
        out["subscription_id"] = m.group(1).lower()

    m = RE_BRANCH.search(message)
    if m:
        out["branch"] = m.group(1).strip()

    m = RE_PR_TITLE.search(message)
    if m:
        out["pr_title"] = m.group(1).strip()

    m = RE_THRESHOLD.search(message)
    if m:
        try:
            out["threshold"] = int(m.group(1))
        except Exception:
            pass

    return out

# ---------- Azure actions (SDK version) ----------

def get_credentials():
    """Authenticate with Azure using service principal credentials from .env"""
    try:
        tenant_id = os.getenv("AZURE_TENANT_ID")
        client_id = os.getenv("AZURE_CLIENT_ID")
        client_secret = os.getenv("AZURE_CLIENT_SECRET")

        print(f"DEBUG - Tenant ID: '{tenant_id}'")
        print(f"DEBUG - Client ID: '{client_id}'")
        print(f"DEBUG - Client Secret length: {len(client_secret) if client_secret else 'None'}")

        return ClientSecretCredential(
            tenant_id=tenant_id,
            client_id=client_id,
            client_secret=client_secret
        )
    except Exception as e:
        raise RuntimeError(f"❌ Credential error: {e}")

def create_resource_group(subscription_id: str, resource_group_name: str, location: str | None = None) -> str:
    """Create an Azure resource group using Azure SDK"""
    try:
        loc = (location or "eastus").lower().replace(" ", "")
        clean_name = (
            resource_group_name.strip()
            .lower()
            .replace(" ", "-")
            .replace("_", "-")
        )
        rg_name = f"{clean_name}-ai"

        credential = get_credentials()
        client = ResourceManagementClient(credential, subscription_id)

        rg_result = client.resource_groups.create_or_update(
            rg_name,
            {"location": loc}
        )

        return f"✅ Created resource group '{rg_result.name}' in '{rg_result.location}' (subscription {subscription_id})."

    except Exception as e:
        return f"❌ Azure SDK error: {str(e)}"

def create_logworkspace(subscription_id: str, resource_group_name: str, workspace_name: str, location: str | None = None) -> str:
    """Create a Log Analytics Workspace in a given Resource Group."""
    try:
        from azure.mgmt.loganalytics import LogAnalyticsManagementClient
        from azure.mgmt.loganalytics.models import Workspace

        loc = (location or "eastus").lower().replace(" ", "")
        clean_name = (
            workspace_name.strip()
            .lower()
            .replace(" ", "-")
            .replace("_", "-")
        )
        ws_name = f"{clean_name}-law"

        credential = get_credentials()
        client = LogAnalyticsManagementClient(credential, subscription_id)

        ws_params = Workspace(location=loc, sku={"name": "PerGB2018"})
        ws_result = client.workspaces.begin_create_or_update(
            resource_group_name,
            ws_name,
            ws_params
        ).result()

        return f"✅ Created Log Analytics workspace '{ws_result.name}' in resource group '{resource_group_name}' ({ws_result.location})."

    except Exception as e:
        return f"❌ Azure SDK error (log workspace): {str(e)}"

# ---------- Chat entry point ----------

def get_chat_response(message: str) -> str:
    """Main entry point used by FastAPI route."""
    intent = classify_intent(message)
    entities = extract_entities(message) or {}

    # quick fallback: try to parse missing entities directly from the message
    parsed = parse_entities_from_message(message)
    # merge parsed into entities when not present
    for k, v in parsed.items():
        if not entities.get(k):
            entities[k] = v

    # Existing intents
    if intent == "create_resource_group":
        subscription_id = entities.get("subscription_id")
        rg_name = entities.get("resource_group_name")
        location = entities.get("location")

        missing = []
        if not subscription_id:
            missing.append("subscription ID")
        if not rg_name:
            missing.append("resource group name")

        if missing:
            return (
                "I can create the resource group for you. "
                f"Please provide: {', '.join(missing)}"
                + ("" if location else " (location optional; defaults to eastus)")
            )

        return create_resource_group(subscription_id, rg_name, location)

    elif intent == "create_logworkspace":
        subscription_id = entities.get("subscription_id")
        rg_name = entities.get("resource_group_name")
        ws_name = entities.get("workspace_name")
        location = entities.get("location")

        missing = []
        if not subscription_id:
            missing.append("subscription ID")
        if not rg_name:
            missing.append("resource group name")
        if not ws_name:
            missing.append("workspace name")

        if missing:
            return (
                "I can create the Log Analytics workspace for you. "
                f"Please provide: {', '.join(missing)}"
                + ("" if location else " (location optional; defaults to eastus)")
            )

        return create_logworkspace(subscription_id, rg_name, ws_name, location)

    # NEW: create_alert_pr intent -> call azure_deployer.deploy_terraform
    elif intent == "create_alert_pr":
        # Required entities: repo_url, resource_group_name, app_insights_name
        repo_url = entities.get("repo_url") or entities.get("azure_devops_repo_url")
        subscription_id = entities.get("subscription_id") or os.getenv("AZURE_SUBSCRIPTION_ID")
        resource_group = entities.get("resource_group_name")
        app_insights = entities.get("app_insights_name") or entities.get("app_insights")
        branch = entities.get("branch")  # optional
        pr_title = entities.get("pr_title")  # optional
        threshold = entities.get("threshold") or 100

        missing = []
        if not repo_url:
            missing.append("Azure DevOps repo URL")
        if not subscription_id:
            missing.append("subscription ID")
        if not resource_group:
            missing.append("resource group name")
        if not app_insights:
            missing.append("Application Insights name")

        if missing:
            return (
                "I can create the alert PR for you. "
                f"Please provide: {', '.join(missing)}"
            )

        # ensure AZURE_SUBSCRIPTION_ID is set for the deployer/template
        if subscription_id and not os.getenv("AZURE_SUBSCRIPTION_ID"):
            os.environ["AZURE_SUBSCRIPTION_ID"] = subscription_id

        try:
            # call the deployer (this returns dict with push and pr info)
            result = deploy_terraform(
                repo_url=repo_url,
                resource_group=resource_group,
                app_insights_name=app_insights,
                new_branch=branch,
                pr_title=pr_title,
                threshold=int(threshold) if str(threshold).isdigit() else 100
            )

            pr = result.get("pr", {})
            push = result.get("push", {})

            pr_id = pr.get("pullRequestId")
            pr_url = pr.get("url") or pr.get("remoteUrl") or pr.get("pullRequestLink")
            push_url = push.get("url") or push.get("remoteUrl")

            return (
                f"✅ Created branch and opened PR.\n"
                f"PR id: {pr_id}\n"
                f"PR link: {pr_url}\n"
                f"(Push info: {push_url})"
            )
        except Exception as e:
            # return a helpful message (don't leak secrets)
            return f"❌ Failed to create PR: {str(e)}"

    # fallback: general chat
    general = AzureChatOpenAI(
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
        deployment_name=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o"),
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-05-01-preview"),
        api_key=os.getenv("AZURE_OPENAI_API_KEY"),
        temperature=0.7,
    )
    resp = general.invoke(message)
    return resp.content
