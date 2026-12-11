import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import select

from app.db.models import Medicine
from app.errors import (
    InsufficientStockError, InvalidTransitionError, NotFoundError, ValidationFailedError,
)
from app.main import create_app
from app.schemas.common import ErrorResponse
from app.schemas.medicines import AdjustIn, MedicineOut
from app.schemas.orders import OrderCreate, OrderOut
from app.schemas.pharmacies import PaymentIn
from app.services import orders, pharmacies

RAISERS = {
    "missing": NotFoundError("Order not found", order_id=7),
    "stock": InsufficientStockError("Not enough stock for Dolo", available=3, requested=5),
    "transition": InvalidTransitionError("can't go from DELIVERED to PLACED"),
    "invalid": ValidationFailedError("A cancel reason is required"),
    "crash": RuntimeError("secret internal detail: db password"),
}


@pytest.fixture(scope="module")
def api():
    app = create_app()

    @app.get("/boom/{kind}")
    def boom(kind: str):
        raise RAISERS[kind]

    @app.post("/echo")
    def echo(body: OrderCreate):
        return body

    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize(
    ("kind", "status", "code"),
    [
        ("missing", 404, "NOT_FOUND"),
        ("stock", 409, "INSUFFICIENT_STOCK"),
        ("transition", 409, "INVALID_TRANSITION"),
        ("invalid", 422, "VALIDATION_FAILED"),
    ],
)
def test_business_errors_become_clean_json(api, kind, status, code):
    r = api.get(f"/boom/{kind}")
    assert r.status_code == status
    body = ErrorResponse.model_validate(r.json())  # always the same shape
    assert body.error.code == code
    assert body.error.message == RAISERS[kind].message


def test_error_details_are_included(api):
    assert api.get("/boom/stock").json()["error"]["details"] == {"available": 3, "requested": 5}


def test_crash_hides_the_stack_trace(api):
    r = api.get("/boom/crash")
    assert r.status_code == 500
    assert r.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in r.text and "Traceback" not in r.text


def test_bad_request_body_lists_the_fields(api):
    r = api.post("/echo", json={"pharmacy_id": 1, "items": [{"medicine_id": 1, "quantity": 0}]})
    assert r.status_code == 422
    error = r.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["details"]["fields"][0]["field"] == "items.0.quantity"


def test_unknown_route_uses_same_shape(api):
    r = api.get("/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize(
    "body",
    [
        {"pharmacy_id": 1, "items": []},
        {"pharmacy_id": 1, "items": [{"medicine_id": 2, "quantity": 1}, {"medicine_id": 2, "quantity": 3}]},
        {"pharmacy_id": 1, "items": [{"medicine_id": 2, "quantity": 1}], "price": 1},  # unknown field
    ],
)
def test_order_create_rejects_bad_input(body):
    with pytest.raises(ValidationError):
        OrderCreate.model_validate(body)


def test_other_inputs():
    with pytest.raises(ValidationError):
        AdjustIn(change=0, note="zero")
    with pytest.raises(ValidationError):
        PaymentIn(amount="10.555")
    assert AdjustIn(change=-2, note="  damaged  ").note == "damaged"


def test_response_schemas_read_real_rows(seeded_db, today):
    pcm = seeded_db.scalar(select(Medicine).where(Medicine.sku == "PCM650-15"))
    star = pharmacies.get_by_phone(seeded_db, "919999999999")
    order = orders.place_order(seeded_db, star.id, [(pcm.id, 2)], today=today)

    out = OrderOut.model_validate(order)
    assert out.pharmacy.name == "Star Pharmacy"
    assert out.items[0].medicine.sku == "PCM650-15"
    assert out.total_amount == order.total_amount
    assert MedicineOut.model_validate(pcm).sku == "PCM650-15"
    assert '"total_amount"' in out.model_dump_json()
