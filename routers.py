"""Database router for the customddlchangeslog model in the kan_sync_updated_layers app."""


class CustomDDLChangesLogRouter:
    """Router for the customddlchangeslog model."""

    datastore = 'datastore'
    app_label = 'kan_sync_updated_layers'
    model_names = ['customddlchangeslog']

    def db_for_read(self, model, **hints):
        """Return the database for read operations on the customddlchangeslog model."""

        if model._meta.app_label == self.app_label and model._meta.model_name in self.model_names:
            return self.datastore
        return None

    def db_for_write(self, model, **hints):
        """Return the database for write operations on the customddlchangeslog model."""

        if model._meta.app_label == self.app_label and model._meta.model_name in self.model_names:
            return self.datastore
        return None

    def allow_relation(self, obj1, obj2, **hints):
        """Allow relations between objects of the customddlchangeslog model and other models."""

        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        """Allow migrations for the customddlchangeslog model only on the datastore database."""

        if app_label == self.app_label and model_name in self.model_names:
            return db == self.datastore
        return None
