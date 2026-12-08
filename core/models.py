from django.db import models


class AIExplanationRecord(models.Model):
    """Cached, traceable AI or deterministic decision-support explanation."""

    class ExplanationType(models.TextChoices):
        STOCKOUT = 'stockout', 'Stockout Prediction'
        REDISTRIBUTION = 'redistribution', 'Redistribution Proposal'
        PROCUREMENT = 'procurement', 'Procurement Recommendation'
        DAILY_SUMMARY = 'daily_summary', 'Daily Supply Summary'

    class Status(models.TextChoices):
        AI_GENERATED = 'ai_generated', 'AI Generated'
        DETERMINISTIC_FALLBACK = 'deterministic_fallback', 'Deterministic Fallback'
        ERROR_FALLBACK = 'error_fallback', 'Error Fallback'

    explanation_type = models.CharField(
        max_length=32,
        choices=ExplanationType.choices,
        db_index=True,
    )
    target_key = models.CharField(max_length=64, db_index=True)
    provider = models.CharField(max_length=32, default='deterministic')
    model_name = models.CharField(max_length=64, default='deterministic-template')
    summary = models.TextField()
    key_evidence = models.JSONField(default=list, blank=True)
    risk_explanation = models.TextField()
    recommended_next_step = models.TextField()
    source_references = models.JSONField(default=dict, blank=True)
    context_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=24,
        choices=Status.choices,
        default=Status.DETERMINISTIC_FALLBACK,
    )
    reference_date = models.DateField()
    generated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-generated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['explanation_type', 'target_key'],
                name='uniq_ai_expl_type_key',
            ),
        ]

    def __str__(self) -> str:
        return f'{self.explanation_type}:{self.target_key} [{self.status}]'
