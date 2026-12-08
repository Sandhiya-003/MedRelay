from datetime import date

from django.conf import settings
from django.shortcuts import render


def get_reference_date() -> date:
    """Return the configured MedRelay reference date (defaults to 2026-12-07)."""
    raw = getattr(settings, 'MEDRELAY_REFERENCE_DATE', '2026-12-07')
    if not raw or str(raw).strip().lower() == 'today':
        return date.today()
    return date.fromisoformat(str(raw).strip())


def render_module_placeholder(
    request,
    *,
    nav_key: str,
    title: str,
    subtitle: str,
    app_name: str,
    planned_capabilities: list[str],
):
    """Render a consistent foundation placeholder page for modular MedRelay apps."""
    context = {
        'active_nav': nav_key,
        'page_title': title,
        'page_subtitle': subtitle,
        'app_name': app_name,
        'planned_capabilities': planned_capabilities,
    }
    return render(request, 'core/module_placeholder.html', context)
