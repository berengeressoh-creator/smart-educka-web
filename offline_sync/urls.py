from django.urls import path

from . import views

app_name = "offline_sync"

urlpatterns = [
    path("manifest.json", views.pwa_manifest, name="pwa_manifest"),
    path("service-worker.js", views.service_worker, name="service_worker"),
    path("offline-fallback/", views.offline_fallback, name="offline_fallback"),
    path("offline/", views.sync_dashboard, name="sync_dashboard"),
    path("offline/conflits/", views.conflict_list, name="conflict_list"),
    path("api/sync/bootstrap-data/", views.BootstrapDataAPIView.as_view(), name="bootstrap_data"),
    path("api/sync/push/", views.SyncPushAPIView.as_view(), name="sync_push"),
    path("api/sync/pull/", views.SyncPullAPIView.as_view(), name="sync_pull"),
    path("api/sync/status/", views.SyncStatusAPIView.as_view(), name="sync_status"),
    path("api/offline-payments/sync/", views.OfflinePaymentSyncAPIView.as_view(), name="offline_payment_sync"),
]
