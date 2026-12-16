"""The relay of model calls (ADR-184): a small listener on a Unix socket that forwards the model calls of an external coding agent to the
provider the run was started with, with the provider's key, which never enters the job.

``tokens`` is the owner of the run tokens, ``forward`` the endpoint table and the forwarding, ``app`` the ASGI application, ``server`` the
listener that is started and stopped with the application.
"""
