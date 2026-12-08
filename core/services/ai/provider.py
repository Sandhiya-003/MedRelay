from dataclasses import dataclass
import json
import logging
import urllib.error
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)


@dataclass
class AIConfig:
    enabled: bool
    provider: str
    api_key: str
    model: str
    timeout_seconds: int
    max_retries: int

    @classmethod
    def from_settings(cls) -> 'AIConfig':
        return cls(
            enabled=bool(getattr(settings, 'AI_ENABLED', False)),
            provider=str(getattr(settings, 'AI_PROVIDER', 'groq')).strip().lower(),
            api_key=str(getattr(settings, 'AI_API_KEY', '')).strip(),
            model=str(getattr(settings, 'AI_MODEL', 'llama-3.3-70b-versatile')).strip(),
            timeout_seconds=max(3, int(getattr(settings, 'AI_TIMEOUT_SECONDS', 15))),
            max_retries=max(0, int(getattr(settings, 'AI_MAX_RETRIES', 1))),
        )


@dataclass
class ProviderResponse:
    ok: bool
    provider: str
    model: str
    data: dict | None = None
    error_reason: str = ''


def _extract_json_object(raw_text: str) -> dict | None:
    text = (raw_text or '').strip()
    if not text:
        return None
    if text.startswith('```'):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = '\n'.join(lines[1:-1]).strip()
            if text.startswith('json'):
                text = text[4:].strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start = text.find('{')
        end = text.rfind('}')
        if start == -1 or end <= start:
            return None
        try:
            parsed = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _validate_structured_payload(payload: dict | None) -> bool:
    if not isinstance(payload, dict):
        return False
    required_str = ('summary', 'risk_explanation', 'recommended_next_step')
    for key in required_str:
        val = payload.get(key)
        if not isinstance(val, str) or not val.strip():
            return False
    evidence = payload.get('key_evidence')
    if not isinstance(evidence, list) or not all(isinstance(x, str) and x.strip() for x in evidence):
        return False
    return True


def _call_groq(system_prompt: str, user_prompt: str, config: AIConfig) -> str:
    url = 'https://api.groq.com/openai/v1/chat/completions'
    body = json.dumps(
        {
            'model': config.model,
            'temperature': 0.1,
            'response_format': {'type': 'json_object'},
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt},
            ],
        }
    ).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {config.api_key}',
        },
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
        resp_data = json.loads(resp.read().decode('utf-8'))
    return resp_data['choices'][0]['message']['content']


def _call_gemini(system_prompt: str, user_prompt: str, config: AIConfig) -> str:
    url = (
        f'https://generativelanguage.googleapis.com/v1beta/models/{config.model}'
        f':generateContent?key={config.api_key}'
    )
    body = json.dumps(
        {
            'systemInstruction': {'parts': [{'text': system_prompt}]},
            'contents': [{'role': 'user', 'parts': [{'text': user_prompt}]}],
            'generationConfig': {
                'temperature': 0.1,
                'responseMimeType': 'application/json',
            },
        }
    ).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=body,
        headers={'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
        resp_data = json.loads(resp.read().decode('utf-8'))
    return resp_data['candidates'][0]['content']['parts'][0]['text']


def call_llm_provider(
    *,
    system_prompt: str,
    user_prompt: str,
    config: AIConfig | None = None,
) -> ProviderResponse:
    """Invoke the configured LLM provider with timeout, retry, and strict schema validation."""
    cfg = config or AIConfig.from_settings()
    if not cfg.enabled:
        return ProviderResponse(
            ok=False,
            provider=cfg.provider,
            model=cfg.model,
            error_reason='AI integration is disabled (AI_ENABLED=False).',
        )
    if not cfg.api_key:
        return ProviderResponse(
            ok=False,
            provider=cfg.provider,
            model=cfg.model,
            error_reason='AI_API_KEY is not configured.',
        )
    if cfg.provider not in ('groq', 'gemini'):
        return ProviderResponse(
            ok=False,
            provider=cfg.provider,
            model=cfg.model,
            error_reason=f'Unsupported AI_PROVIDER "{cfg.provider}".',
        )

    last_err = ''
    for attempt in range(cfg.max_retries + 1):
        try:
            if cfg.provider == 'groq':
                raw = _call_groq(system_prompt, user_prompt, cfg)
            else:
                raw = _call_gemini(system_prompt, user_prompt, cfg)
            parsed = _extract_json_object(raw)
            if _validate_structured_payload(parsed):
                return ProviderResponse(
                    ok=True,
                    provider=cfg.provider,
                    model=cfg.model,
                    data=parsed,
                )
            last_err = 'Provider returned invalid or incomplete JSON structure.'
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError) as exc:
            last_err = f'{type(exc).__name__} on attempt {attempt + 1}'
            logger.warning('MedRelay AI provider call failed (%s): %s', cfg.provider, last_err)

    return ProviderResponse(
        ok=False,
        provider=cfg.provider,
        model=cfg.model,
        error_reason=last_err or 'Unknown provider error.',
    )
