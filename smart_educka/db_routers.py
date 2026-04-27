class EcommerceAdminRouter:
    route_app_labels = {"shop"}
    ecommerce_alias = "ecommerce"

    def db_for_read(self, model, **hints):
        if model._meta.app_label in self.route_app_labels:
            return self.ecommerce_alias
        return None

    def db_for_write(self, model, **hints):
        if model._meta.app_label in self.route_app_labels:
            return self.ecommerce_alias
        return None

    def allow_relation(self, obj1, obj2, **hints):
        if obj1._state.db and obj1._state.db == obj2._state.db:
            return True
        if obj1._meta.app_label in self.route_app_labels or obj2._meta.app_label in self.route_app_labels:
            return False
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label in self.route_app_labels:
            return db == self.ecommerce_alias
        if db == self.ecommerce_alias:
            return False
        return None
