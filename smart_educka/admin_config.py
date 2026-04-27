from django.contrib.admin.apps import AdminConfig


class SamolAdminConfig(AdminConfig):
    default_site = "smart_educka.admin_site.SamolAdminSite"
