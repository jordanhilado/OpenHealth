"""Owner-configured model clients. Credentials never enter the profile or portable backups."""

import base64
import json
import os
import re
from urllib.parse import quote, urlsplit

from cryptography.fernet import Fernet, InvalidToken

from . import store
from .model import Problem, text


# Destinations are fixed, never supplied by a browser alongside credentials.
PROVIDERS = {
    "anthropic": ("Claude (Anthropic)", "https://api.anthropic.com/v1/messages", "claude-sonnet-5-5"),
    "openai": ("OpenAI", "https://api.openai.com/v1/chat/completions", "gpt-5-mini"),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/models", "gemini-3.1-flash-lite"),
    "mistral": ("Mistral", "https://api.mistral.ai/v1/chat/completions", "mistral-small-latest"),
    "xai": ("xAI", "https://api.x.ai/v1/chat/completions", ""),
    "groq": ("Groq", "https://api.groq.com/openai/v1/chat/completions", ""),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/chat/completions", ""),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", ""),
    "azure": ("Azure OpenAI", "", ""),
    "compatible": ("OpenAI-compatible", "", ""),
}


def endpoint(provider):
    fixed = PROVIDERS[provider][1]
    if fixed:
        return fixed
    name = "OPENHEALTH_AZURE_URL" if provider == "azure" else "OPENHEALTH_COMPATIBLE_URL"
    base = os.environ.get(name, "").rstrip("/")
    url = urlsplit(base)
    if not url.hostname or url.scheme != "https" or url.username or url.password or url.query or url.fragment:
        raise Problem(f"Set {name} on the server to an HTTPS API base URL, including the version path.", 409)
    return base + "/chat/completions"


def validated(provider, model, api_key):
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise Problem("Choose a supported inference provider.")
    model = text(model or PROVIDERS[provider][2], "Model ID", 150)
    if not re.fullmatch(r"[A-Za-z0-9][\w.:/-]*", model) or ".." in model:
        raise Problem("Enter a valid model ID.")
    secret = text(api_key, "API key", 4096)
    if not secret.isascii() or not all(33 <= ord(c) < 127 for c in secret):
        raise Problem("API keys cannot contain whitespace or control characters.")
    return {"provider": provider, "model": model, "api_key": secret, "url": endpoint(provider)}


def save(db, key, data):
    provider = data.get("provider")
    if provider == "server":
        db.execute("DELETE FROM settings WHERE key='inference'")
        return
    if provider in ("off", "ollama"):
        if provider == "ollama" and not os.environ.get("OPENHEALTH_OLLAMA"):
            raise Problem("Set OPENHEALTH_OLLAMA on the server before choosing Ollama.", 409)
        config = {"provider": provider}
    else:
        config = validated(provider, data.get("model"), data.get("api_key"))
    store.put(db, "inference", Fernet(key).encrypt(store.encoded(config).encode()).decode())


def active(db, key):
    stored = store.get(db, "inference")
    if stored:
        try:
            return json.loads(Fernet(key).decrypt(stored))
        except InvalidToken as exc:
            raise Problem("Unable to unlock AI settings. Replace the provider key in Settings.", 409) from exc
    provider = os.environ.get("OPENHEALTH_AI_PROVIDER", "").strip().lower()
    if not provider:
        provider = "ollama" if os.environ.get("OPENHEALTH_OLLAMA") else "off"
    if provider in ("off", "ollama"):
        return {"provider": provider}
    # Never opt in just because an unrelated CLI or editor supplied an API key.
    secret = os.environ.get("OPENHEALTH_AI_KEY") or os.environ.get(provider.upper() + "_API_KEY")
    return validated(provider, os.environ.get("OPENHEALTH_AI_MODEL"), secret)


def public(db, key):
    choices = [{"id": k, "label": value[0], "model": value[2]} for k, value in PROVIDERS.items()
               if value[1] or os.environ.get("OPENHEALTH_AZURE_URL" if k == "azure" else "OPENHEALTH_COMPATIBLE_URL")]
    result = {"ai_choices": choices, "ollama": bool(os.environ.get("OPENHEALTH_OLLAMA")),
              "ai_override": bool(store.get(db, "inference")), "ai": False, "remote": False}
    try:
        config = active(db, key)
        if config["provider"] in PROVIDERS and config["url"] != endpoint(config["provider"]):
            raise Problem("Server endpoint changed. Save the key again for this provider.", 409)
    except Problem as exc:
        return result | {"provider_error": str(exc)}
    name = config["provider"]
    if name == "off":
        return result
    if name == "ollama":
        return result | {"ai": result["ollama"], "provider": name, "provider_name": "Ollama",
                         "model": os.environ.get("OPENHEALTH_MODEL") or "gemma3:4b"}
    if os.environ.get("OPENHEALTH_OFFLINE") == "1":
        return result | {"provider_error": "Remote AI is blocked by OPENHEALTH_OFFLINE."}
    return result | {"ai": True, "remote": True, "provider": name, "provider_name": PROVIDERS[name][0],
                     "model": config["model"], "destination": urlsplit(config["url"]).hostname}


def selected(db, key, name, consent):
    config = active(db, key)
    if name == "ollama" and config["provider"] == "ollama":
        return None
    if name != config["provider"] or name not in PROVIDERS or config["url"] != endpoint(name):
        raise Problem("The selected model is not available. Review AI settings.", 409)
    if os.environ.get("OPENHEALTH_OFFLINE") == "1" or consent is not True:
        raise Problem("Cloud requests need explicit permission and online mode.", 403)
    return config


def strict_schema(value):
    if not isinstance(value, dict):
        return value
    result = {k: strict_schema(v) for k, v in value.items() if k not in ("minItems", "maxItems")}
    if value.get("type") == "object":
        result["additionalProperties"] = False
    return result


def complete(request_json, config, system, prompt, *, image=None, mime=None, history=(), schema=None):
    provider, model, key = config["provider"], config["model"], config["api_key"]
    label = PROVIDERS[provider][0]
    url = config["url"]
    encoded = base64.b64encode(image).decode() if image else None
    if schema:
        schema = strict_schema(schema)
        system += "\nReturn only valid JSON conforming to this schema: " + store.encoded(schema)
    if provider == "anthropic":
        headers = {"x-api-key": key, "anthropic-version": "2026-10-21"}
        content = [{"type": "text", "text": prompt}]
        if encoded:
            content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": mime, "data": encoded}})
        body = {"model": model, "max_tokens": 8192, "system": system,
                "messages": [*history, {"role": "user", "content": content}]}
        if schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
    elif provider == "gemini":
        headers = {"x-goog-api-key": key}
        url += "/" + quote(model, safe="") + ":generateContent"
        parts = [{"text": prompt}]
        if encoded:
            parts.insert(0, {"inlineData": {"mimeType": mime, "data": encoded}})
        contents = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                    for m in history]
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [*contents, {"role": "user", "parts": parts}]}
        if schema:
            body["generationConfig"] = {"responseMimeType": "application/json", "responseJsonSchema": schema}
    else:
        headers = {"api-key": key} if provider == "azure" else {"Authorization": "Bearer " + key}
        content = prompt
        if encoded:
            content = [{"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}]
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             *history, {"role": "user", "content": content}]}
        if schema:
            body["response_format"] = ({"type": "json_schema", "json_schema": {
                "name": "openhealth", "schema": schema, "strict": True}}
                if provider in ("openai", "azure") else {"type": "json_object"})
    result = request_json(label, "POST", url, headers=headers, json=body)
    try:
        if provider == "anthropic":
            reply = "\n".join(b["text"] for b in result["content"] if b["type"] == "text")
        elif provider == "gemini":
            parts = result["candidates"][0]["content"]["parts"]
            reply = "\n".join(b["text"] for b in parts if "text" in b and not b.get("thought"))
        else:
            reply = result["choices"][0]["message"]["content"]
    except (KeyError, TypeError, IndexError) as exc:
        raise Problem(f"{label} did not return a usable model response.", 502) from exc
    if not isinstance(reply, str) or not reply.strip():
        raise Problem(f"No answer from {label}. Check model access and input support.", 502)
    return reply.strip()
