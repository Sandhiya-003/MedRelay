import time

from django.core.management.base import BaseCommand

from core.services.ai.provider import AIConfig, call_llm_provider


class Command(BaseCommand):
    help = 'Safely verify live AI provider connectivity and structured JSON response without mutating records.'

    def handle(self, *args, **options):
        cfg = AIConfig.from_settings()
        self.stdout.write(f'AI Configuration: enabled={cfg.enabled}, provider={cfg.provider}, model={cfg.model}')

        if not cfg.enabled:
            self.stdout.write(
                self.style.WARNING('AI_ENABLED is False. Live verification is pending; deterministic fallback is active.')
            )
            return

        if not cfg.api_key:
            self.stdout.write(
                self.style.WARNING('AI_API_KEY is not configured. Live verification is pending.')
            )
            return

        sys_prompt = (
            'Return ONLY a valid JSON object with keys: '
            '"summary" (string), "key_evidence" (array of 1 string), '
            '"risk_explanation" (string), "recommended_next_step" (string).'
        )
        usr_prompt = 'Confirm MedRelay AI provider connectivity in 1 short sentence.'

        t0 = time.perf_counter()
        resp = call_llm_provider(system_prompt=sys_prompt, user_prompt=usr_prompt, config=cfg)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        if resp.ok and resp.data:
            self.stdout.write(
                self.style.SUCCESS(
                    f'Live AI provider verified ({resp.provider}/{resp.model}) in {elapsed_ms} ms.'
                )
            )
            self.stdout.write(f"  Summary: {resp.data.get('summary')}")
        else:
            self.stdout.write(
                self.style.ERROR(
                    f'Live AI provider check failed ({resp.provider}/{resp.model}) after {elapsed_ms} ms: '
                    f'{resp.error_reason}'
                )
            )
