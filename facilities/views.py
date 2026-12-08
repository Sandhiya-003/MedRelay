from core.utils import render_module_placeholder


def index(request):
    """Foundation placeholder for healthcare facility directory and profiles."""
    return render_module_placeholder(
        request,
        nav_key='facilities',
        title='Facilities',
        subtitle='Directory of participating hospitals, clinics, and regional pharmacy hubs.',
        app_name='facilities',
        planned_capabilities=[
            'Facility registry with bed capacity, catchment region, and cold-chain capability',
            'Telemetry sync status and pharmacy point-of-contact directory',
            'Facility-level par configuration and stock health scorecards',
        ],
    )
