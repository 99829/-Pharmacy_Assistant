"""API request/response shapes (Pydantic). These are the API's public contract.

Responses read straight from ORM objects (`from_attributes`), so endpoints can
return a model and FastAPI shapes it. Service-level models that are already
API-shaped (PharmacySummary, PharmacyDetail, InventoryAlert) are reused as-is.
"""
