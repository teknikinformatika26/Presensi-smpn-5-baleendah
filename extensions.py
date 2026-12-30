from flask import current_app
from pymongo import MongoClient


class MongoExtension:
    def __init__(self):
        self._client = None

    def init_app(self, app, mongo_client=None):
        if mongo_client is not None:
            self._client = mongo_client
            app.extensions["mongo_client"] = mongo_client
            return

        client = MongoClient(
            app.config["MONGODB_URI"],
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
        )
        self._client = client
        app.extensions["mongo_client"] = client

    @property
    def db(self):
        return current_app.extensions["mongo_client"][current_app.config["MONGODB_DATABASE"]]


mongo = MongoExtension()
