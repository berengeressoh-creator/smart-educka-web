# smart_educka/urls.py
from django.contrib import admin
from django.urls import path, include
from django.urls import re_path
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static

from smart_educka import portal_views
from smart_educka.views import dashboard, satech_public_asset, satech_site, site_quote_request_api

urlpatterns = [
    path("admin/", admin.site.urls),

    # Auth
    path(
        "accounts/login/",
        portal_views.multi_portal_login,
        name="login",
    ),
    path(
        "accounts/logout/",
        auth_views.LogoutView.as_view(next_page="/accounts/login/"),
        name="logout",
    ),

    # Home (dashboard)
    path("", include("offline_sync.urls")),
    path("", dashboard, name="dashboard"),
    path("portail/professeur/", portal_views.teacher_dashboard, name="teacher_dashboard"),
    path("portail/professeur/classes/", portal_views.teacher_classes, name="teacher_classes"),
    path("portail/professeur/eleves/", portal_views.teacher_students, name="teacher_students"),
    path("portail/professeur/evaluations/", portal_views.teacher_evaluations, name="teacher_evaluations"),
    path("portail/professeur/evaluations/options/", portal_views.teacher_evaluation_form_options, name="teacher_evaluation_form_options"),
    path("portail/professeur/evaluations/<int:pk>/notes/", portal_views.teacher_evaluation_notes, name="teacher_evaluation_notes"),
    path("portail/professeur/notes/", portal_views.teacher_notes, name="teacher_notes"),
    path("portail/professeur/absences/", portal_views.teacher_absences, name="teacher_absences"),
    path("portail/parent/", portal_views.parent_dashboard, name="parent_dashboard"),
    path("portail/parent/bulletins/<int:pk>/imprimer/", portal_views.parent_bulletin_print, name="parent_bulletin_print"),
    path("site-satech/", satech_site, name="satech_site"),
    path("api/site/devis/", site_quote_request_api, name="site_quote_request_api"),
    re_path(r"^(?:about|services|portfolio|faq|blog|register|fullpageWrapper)/?$", satech_site, name="satech_site_spa"),
    re_path(
        r"^(?P<asset_name>[^/]+\.(?:png|jpg|jpeg|ico|json|txt|PNG|JPG|JPEG))$",
        satech_public_asset,
        name="satech_public_asset",
    ),

    # Apps
    path("ecoles/", include("ecoles.urls")),
    path("classes/", include("classes.urls")),
    path("eleves/", include("students.urls")),
    path('paiements/', include('paiements.urls')),
    path("enseignements/", include("enseignements.urls")),
    path("rapports/", include("reports.urls")),

]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
