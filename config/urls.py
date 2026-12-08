from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('core.urls')),
    path('accounts/', include('accounts.urls')),
    path('facilities/', include('facilities.urls')),
    path('medicines/', include('medicines.urls')),
    path('inventory/', include('inventory.urls')),
    path('predictions/', include('forecasting.urls')),
    path('redistribution/', include('redistribution.urls')),
    path('procurement/', include('procurement.urls')),
]
