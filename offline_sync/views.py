from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.utils import timezone
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from enseignements.models import AbsenceEleve, Evaluation, NoteEvaluation
from paiements.models import Paiement

from .models import SyncConflict, SyncOperationLog
from .serializers import OfflinePaymentSyncSerializer, SyncPushSerializer
from .services import (
    active_school_from_request,
    bootstrap_payload,
    serialize_absence,
    serialize_evaluation,
    serialize_note,
    serialize_payment,
    sync_absences,
    sync_evaluation,
    sync_grades,
    sync_offline_payment_payload,
)


def pwa_manifest(request):
    return JsonResponse(
        {
            "name": "Smart-Educka",
            "short_name": "Smart-Educka",
            "description": "Application de gestion scolaire Smart-Educka avec mode hors ligne.",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": "#f5f8fc",
            "theme_color": "#0f766e",
            "orientation": "any",
            "icons": [
                {"src": static("satech_public/logo192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                {"src": static("satech_public/logo512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
            ],
        }
    )


def service_worker(request):
    js = """
const CACHE_VERSION = 'smart-educka-pwa-v1';
const STATIC_CACHE = `${CACHE_VERSION}:static`;
const PAGE_CACHE = `${CACHE_VERSION}:pages`;
const APP_SHELL = [
  '/',
  '/offline/',
  '/offline-fallback/',
  '/static/css/app.css',
  '/static/css/offline.css',
  '/static/js/offline_db.js',
  '/static/js/offline_app.js',
  '/static/img/favicon.ico'
];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(STATIC_CACHE).then((cache) => cache.addAll(APP_SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((key) => !key.startsWith(CACHE_VERSION)).map((key) => caches.delete(key))))
      .then(() => self.clients.claim())
  );
});

const isApiRequest = (url) => url.pathname.startsWith('/api/') || url.pathname.startsWith('/offline-payments/');
const isUnsafeNavigation = (url) => url.pathname.startsWith('/admin/') || url.pathname.startsWith('/accounts/logout/');

self.addEventListener('fetch', (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || request.method !== 'GET') {
    return;
  }
  if (isApiRequest(url)) {
    return;
  }
  if (request.mode === 'navigate') {
    event.respondWith(
      fetch(request)
        .then((response) => {
          if (!isUnsafeNavigation(url) && response && response.status === 200) {
            const copy = response.clone();
            caches.open(PAGE_CACHE).then((cache) => cache.put(request, copy));
          }
          return response;
        })
        .catch(() => caches.match(request).then((cached) => cached || caches.match('/offline-fallback/')))
    );
    return;
  }
  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) return cached;
      return fetch(request).then((response) => {
        if (response && response.status === 200 && ['style', 'script', 'image', 'font'].includes(request.destination)) {
          const copy = response.clone();
          caches.open(STATIC_CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      });
    })
  );
});

self.addEventListener('sync', (event) => {
  if (event.tag === 'smart-educka-sync') {
    event.waitUntil(self.clients.matchAll().then((clients) => {
      clients.forEach((client) => client.postMessage({type: 'SMART_EDUCKA_BACKGROUND_SYNC'}));
    }));
  }
});
"""
    response = HttpResponse(js, content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def offline_fallback(request):
    return render(request, "offline_sync/offline_fallback.html")


@login_required
def sync_dashboard(request):
    conflicts = SyncConflict.objects.filter(user=request.user, status="OPEN").order_by("-created_at")[:20]
    logs = SyncOperationLog.objects.filter(user=request.user).order_by("-created_at")[:30]
    return render(request, "offline_sync/sync_dashboard.html", {"conflicts": conflicts, "logs": logs})


@login_required
def conflict_list(request):
    conflicts = SyncConflict.objects.filter(user=request.user).order_by("-created_at")[:100]
    return render(request, "offline_sync/conflict_list.html", {"conflicts": conflicts})


class BootstrapDataAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(bootstrap_payload(request))


class SyncStatusAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ecole = active_school_from_request(request)
        if ecole is None:
            raise PermissionDenied("Aucune ecole active.")
        return Response(
            {
                "server_time": timezone.now().isoformat(),
                "school_id": ecole.id,
                "open_conflicts": SyncConflict.objects.filter(user=request.user, ecole=ecole, status="OPEN").count(),
                "last_operations": [
                    {
                        "operation_id": log.operation_id,
                        "entity_type": log.entity_type,
                        "operation_type": log.operation_type,
                        "status": log.status,
                        "message": log.message,
                        "created_at": log.created_at.isoformat(),
                    }
                    for log in SyncOperationLog.objects.filter(user=request.user, ecole=ecole).order_by("-created_at")[:20]
                ],
            }
        )


class SyncPullAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        ecole = active_school_from_request(request)
        if ecole is None:
            raise PermissionDenied("Aucune ecole active.")
        evaluations = Evaluation.objects.filter(ecole=ecole).select_related("classe_de_cour", "soumatiere", "periode", "annee_scolaire", "professeur")
        notes = NoteEvaluation.objects.filter(ecole=ecole).select_related("evaluation", "eleve")
        absences = AbsenceEleve.objects.filter(ecole=ecole).select_related("eleve", "classe_de_cour", "periode")
        payments = Paiement.objects.filter(ecole=ecole).select_related("frais", "annee_scolaire")
        return Response(
            {
                "server_time": timezone.now().isoformat(),
                "since": request.GET.get("since") or "",
                "evaluations": [serialize_evaluation(obj) for obj in evaluations[:1000]],
                "notes": [serialize_note(obj) for obj in notes[:2000]],
                "absences": [serialize_absence(obj) for obj in absences[:2000]],
                "payments": [serialize_payment(obj) for obj in payments[:1000]],
                "conflicts": [
                    {
                        "id": conflict.id,
                        "entity_type": conflict.entity_type,
                        "local_id": conflict.local_id,
                        "server_id": conflict.server_id,
                        "reason": conflict.reason,
                        "status": conflict.status,
                        "created_at": conflict.created_at.isoformat(),
                    }
                    for conflict in SyncConflict.objects.filter(user=request.user, ecole=ecole).order_by("-created_at")[:100]
                ],
            }
        )


class SyncPushAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = SyncPushSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ecole = active_school_from_request(request)
        if ecole is None:
            raise PermissionDenied("Aucune ecole active.")

        results = []
        local_mapping = {}
        for operation in serializer.validated_data["operations"]:
            operation_id = operation["operation_id"]
            entity_type = operation["entity_type"].upper()
            log, created = SyncOperationLog.objects.get_or_create(
                user=request.user,
                operation_id=operation_id,
                defaults={
                    "entity_type": entity_type,
                    "operation_type": operation["operation_type"],
                    "ecole": ecole,
                    "status": "PROCESSING",
                },
            )
            if not created and log.status == "SYNCED":
                results.append(
                    {
                        "operation_id": operation_id,
                        "local_entity_id": operation.get("local_entity_id", ""),
                        "entity_type": entity_type,
                        "status": "DUPLICATE",
                        "message": "Operation deja synchronisee.",
                    }
                )
                continue

            payload = operation["payload_json"]
            try:
                if entity_type == "EVALUATION":
                    result = sync_evaluation(request, payload)
                    local_id = operation.get("local_entity_id") or payload.get("local_id")
                    if local_id and result.get("server_evaluation_id"):
                        local_mapping[local_id] = result["server_evaluation_id"]
                elif entity_type == "GRADE":
                    result = sync_grades(request, payload, local_mapping)
                elif entity_type == "ABSENCE":
                    result = sync_absences(request, payload)
                elif entity_type == "PAYMENT":
                    result = sync_offline_payment_payload(request, payload)
                else:
                    result = {"status": "REJECTED", "message": "Type d'entite non supporte."}
                log.status = result.get("status", "SYNCED")
                if log.status == "DUPLICATE":
                    log.status = "SYNCED"
                log.message = result.get("message", "")
                log.save(update_fields=["status", "message"])
                result.update(
                    {
                        "operation_id": operation_id,
                        "local_entity_id": operation.get("local_entity_id", ""),
                        "entity_type": entity_type,
                    }
                )
                results.append(result)
            except (PermissionDenied, ValidationError) as exc:
                message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
                log.status = "REJECTED"
                log.message = message
                log.save(update_fields=["status", "message"])
                results.append(
                    {
                        "operation_id": operation_id,
                        "local_entity_id": operation.get("local_entity_id", ""),
                        "entity_type": entity_type,
                        "status": "REJECTED",
                        "message": message,
                    }
                )
            except Exception as exc:
                log.status = "ERROR"
                log.message = str(exc)
                log.save(update_fields=["status", "message"])
                results.append(
                    {
                        "operation_id": operation_id,
                        "local_entity_id": operation.get("local_entity_id", ""),
                        "entity_type": entity_type,
                        "status": "ERROR",
                        "message": str(exc),
                    }
                )
        return Response({"server_time": timezone.now().isoformat(), "results": results})


class OfflinePaymentSyncAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = OfflinePaymentSyncSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = sync_offline_payment_payload(request, serializer.validated_data)
        return Response(result)
