from django.contrib.admin import AdminSite


class BlogAdminSite(AdminSite):
    module_order = {
        "Category": 0,
        "Work": 1,
        "Post": 2,
        "Favorite": 3,
        "SocialLink": 4,
    }

    def get_app_list(self, request, app_label=None):
        app_list = super().get_app_list(request, app_label)
        for app in app_list:
            if app["app_label"] == "blog":
                app["models"].sort(
                    key=lambda model: self.module_order.get(
                        model["object_name"], len(self.module_order)
                    )
                )
        return app_list
