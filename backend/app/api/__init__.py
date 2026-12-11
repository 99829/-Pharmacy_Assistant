"""HTTP layer. Routers are thin: validate input (schemas), call a service, commit, shape output.

Transaction rule: services flush, the endpoint commits. If a service raises,
the request's session is closed without commit, so nothing is half-saved.
"""
