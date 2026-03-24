import os
import re
from langchain_openai import AzureChatOpenAI

INTENT_PROMPT = """
You are an intent classifier for Azure automation.
Decide the intent of the user message.

Possible intents:
- "create_resource_group"
- "create_logworkspace"
- "create_alert_pr"
- "general_chat"

Rules:
- If the user asks to create/set up a resource group, intent = "create_resource_group".
- If the user asks to create/setup a Log Analytics workspace, intent = "create_logworkspace".
- If the user asks the assistant to create a branch and open a pull request in Azure DevOps that adds a Terraform alert (i.e. create a PR that adds a terraform file to configure a scheduled query alert), intent = "create_alert_pr".
- Otherwise, intent = "general_chat".

Examples:
User: "Create a resource group named dev-rg in East US under subscription 12345"
Intent: create_resource_group

User: "Set up a log analytics workspace called mylogs in rg-test"
Intent: create_logworkspace

User: "Please create a new branch and open a PR in https://dev.azure.com/raiakhilesh/Devops-Infra/_git/Alert-Infra that adds a terraform alert for my app insights 'my-ai' in RG 'LogAnalyticsDefaultResources' under subscription 48724aca-dc6a-4530-a97c-ff752f293ece"
Intent: create_alert_pr

User: "Create a branch feature/alert-1 and add alert.tf file and open PR to main"
Intent: create_alert_pr

User: "Hey, how are you?"
Intent: general_chat

Now classify this message:

{user_input}

Intent only, no explanations.
"""

# Heuristic regexes
DEVOPS_URL_RE = re.compile(r"(https?://dev\.azure\.com/[^\"]+/_git/[^\s'\"<>]+)", re.IGNORECASE)
PR_KEYWORDS_RE = re.compile(r"\b(pull request|open a pr|open pr|create a pr|create pr|pullrequest|pr|open a pull request|create a branch|create branch)\b", re.IGNORECASE)
APPINSIGHTS_RE = re.compile(r"\b(app\s?insights|application insights|appinsights)[\s:'\"]*([A-Za-z0-9\-\_]+)?", re.IGNORECASE)
RG_RE = re.compile(r"\b(resource group|rg)\b", re.IGNORECASE)
SUB_RE = re.compile(r"\b(subscription|subscription id|subscription\s*[:=])\b", re.IGNORECASE)
CLI_RE = re.compile(r"python\b.*azure_deployer\.py|--repo-url\b", re.IGNORECASE)

def get_intent_llm() -> AzureChatOpenAI:
    """Create and return an AzureChatOpenAI client, validating credentials."""
    api_key = os.getenv("AZURE_OPENAI_API_KEY")
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o")
    api_version = os.getenv("AZURE_OPENAI_API_VERSION", "2024-05-01-preview")

    if not endpoint:
        raise RuntimeError("Missing AZURE_OPENAI_ENDPOINT environment variable.")
    if not api_key:
        raise RuntimeError("Missing AZURE_OPENAI_API_KEY environment variable. Please set it in .env or your environment.")

    return AzureChatOpenAI(
        azure_endpoint=endpoint,
        deployment_name=deployment,
        api_version=api_version,
        api_key=api_key,
        temperature=0.0,
    )

def heuristic_intent(message: str) -> str | None:
    """A fast deterministic check for alert-PR intent or other intents."""
    msg = message or ""
    # If there's a dev.azure.com repo URL -> create_alert_pr (be permissive)
    if DEVOPS_URL_RE.search(msg):
        return "create_alert_pr"

    # CLI-style invocation or explicit --repo-url -> create_alert_pr
    if CLI_RE.search(msg):
        return "create_alert_pr"

    # dev.azure.com + PR keywords
    if DEVOPS_URL_RE.search(msg) and PR_KEYWORDS_RE.search(msg):
        return "create_alert_pr"

    # dev.azure.com + appinsights or rg -> create_alert_pr
    if DEVOPS_URL_RE.search(msg) and (APPINSIGHTS_RE.search(msg) or RG_RE.search(msg)):
        return "create_alert_pr"

    # Resource group explicit ask
    if re.search(r"\bcreate (a )?resource group\b", msg, re.IGNORECASE):
        return "create_resource_group"

    # Log analytics workspace explicit ask
    if re.search(r"\b(log analytics|loganalytics|log analytics workspace|workspace)\b", msg, re.IGNORECASE):
        return "create_logworkspace"

    return None

def classify_intent(message: str) -> str:
    # 1) quick heuristic (fast + deterministic)
    try:
        h = heuristic_intent(message)
        if h:
            return h
    except Exception:
        pass

    # 2) LLM fallback for ambiguous/complex phrasing
    try:
        llm = get_intent_llm()
        result = llm.invoke(INTENT_PROMPT.format(user_input=message))
        text = (result.content or "").lower()
        if "create_resource_group" in text:
            return "create_resource_group"
        if "create_logworkspace" in text:
            return "create_logworkspace"
        if "create_alert_pr" in text:
            return "create_alert_pr"
        return "general_chat"
    except Exception as e:
        # Fail-safe: log and return general_chat so your app continues to function.
        print("❌ Intent classification error:", e)
        return "general_chat"