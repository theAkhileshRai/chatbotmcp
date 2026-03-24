import re
from typing import Dict


def extract_entities(text: str) -> Dict[str, str]:
    s = (text or "").strip()
    entities: Dict[str, str] = {}

    # canonical labels
    label_map = {
        "subscription id": "subscription_id", "subscription": "subscription_id", "sub id": "subscription_id", "sub": "subscription_id",
        "resource group": "resource_group_name", "resourcegroup": "resource_group_name", "resource_group": "resource_group_name", "rg": "resource_group_name",
        "workspace name": "workspace_name", "workspace": "workspace_name", "ws": "workspace_name", "log analytics workspace": "workspace_name",
        "location": "location", "region": "location",
    }
    label_keys_re = r"(?:subscription id|subscription|sub id|sub|resource group|resourcegroup|resource_group|rg|workspace name|workspace|ws|log analytics workspace|location|region)"

    # 1) Primary key: value pass (captures "key: value" or "key value")
    key_pattern = rf"(?P<key>\b{label_keys_re}\b)\s*[:\-\s]?\s*(?P<val>[^\n,;]+)"
    for m in re.finditer(key_pattern, s, flags=re.IGNORECASE):
        key_raw = m.group("key").lower().strip()
        val_raw = m.group("val").strip()
        # chop val at next label if accidentally included
        nxt = re.search(label_keys_re, val_raw, flags=re.IGNORECASE)
        if nxt:
            val_raw = val_raw[:nxt.start()].strip()
        # single token split (stop at commas/and/semicolon)
        val = re.split(r"[,;]|\band\b", val_raw, flags=re.IGNORECASE)[0].strip().strip('"')
        mapped = label_map.get(key_raw)
        if mapped and val:
            entities[mapped] = val

    # 2) Strong single-token patterns (fallbacks)
    if "resource_group_name" not in entities:
        m = re.search(r"resource\s*group\s*[:\-\s]\s*([A-Za-z0-9_\-]+)", s, flags=re.IGNORECASE)
        if m:
            entities["resource_group_name"] = m.group(1).strip()

    # subscription GUID fallback
    if "subscription_id" not in entities:
        m = re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", s)
        if m:
            entities["subscription_id"] = m.group(0)

    # location fallback: common regions
    if "location" not in entities:
        loc_match = re.search(r"\b(eastus|east us|east-us|westus|west us|centralus|northcentralus|southindia|westeurope|eastasia|southeastasia|australiaeast|uksouth|ukwest)\b", s, flags=re.IGNORECASE)
        if loc_match:
            entities["location"] = loc_match.group(0).replace(" ", "")

    # 3) Intent-based fallback for workspace name:
    if "workspace_name" not in entities:
        m = re.search(r"\blog\s*workspace\b\s*[:\-\s]?\s*([A-Za-z0-9_\-]+)", s, flags=re.IGNORECASE)
        if not m:
            m = re.search(r"\blogworkspace\b\s*[:\-\s]?\s*([A-Za-z0-9_\-]+)", s, flags=re.IGNORECASE)
        if m:
            entities["workspace_name"] = m.group(1).strip()

    if "workspace_name" not in entities:
        # first colon value that's not a label: split on colons and find first chunk that
        parts = [p.strip() for p in re.split(r":", s) if p.strip()]
        for p in parts:
            if re.match(rf"^(?:{label_keys_re})\b", p, flags=re.IGNORECASE):
                continue
            candidate = p.split()[0].strip().strip(",;")
            if candidate and not re.search(r"^(create|logworkspace|log|workspace)$", candidate, flags=re.IGNORECASE):
                if not re.match(r"[0-9a-fA-F\-]{20,}", candidate):
                    entities["workspace_name"] = candidate
                    break

    # 4) final normalization
    if "resource_group_name" in entities:
        entities["resource_group_name"] = entities["resource_group_name"].strip().replace(" ", "_")
    if "workspace_name" in entities:
        entities["workspace_name"] = entities["workspace_name"].strip().replace(" ", "-")

    return entities
