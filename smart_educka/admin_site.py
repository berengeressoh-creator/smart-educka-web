from django.contrib.admin import AdminSite


class SamolAdminSite(AdminSite):
    site_header = "Administration SAMOL"
    site_title = "Administration SAMOL"
    index_title = "Smart-Educka et E-commerce"

    def get_app_list(self, request, app_label=None):
        app_list = super().get_app_list(request, app_label=app_label)
        preferred_order = [
            "ecoles",
            "students",
            "classes",
            "enseignements",
            "paiements",
            "auth",
            "shop",
        ]
        app_order = {label: index for index, label in enumerate(preferred_order)}
        return sorted(
            app_list,
            key=lambda app: (
                app_order.get(app.get("app_label", ""), len(preferred_order)),
                app.get("name", "").lower(),
            ),
        )
