import os
from dotenv import load_dotenv
from langchain_openai import AzureChatOpenAI
from azure.identity import ClientSecretCredential
from azure.mgmt.resource import ResourceManagementClient
from .entity_extraction import extract_entities
from .intent_classifier import classify_intent

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(dotenv_path=os.path.join(BASE_DIR, ".env"))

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
        # remove printing secret value in production
        # print(f"DEBUG - Client Secret value: '{client_secret}'")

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
    entities = extract_entities(message)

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

    # fallback: general chat
    general = AzureChatOpenAI(
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT"),
        deployment_name=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o"),
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-05-01-preview"),
        api_key=os.getenv("AZURE_OPENAI_API_KEY"),   # 👈 add this
        temperature=0.7,
    )
    resp = general.invoke(message)
    return resp.content