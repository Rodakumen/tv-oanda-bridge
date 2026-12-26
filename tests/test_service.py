# tests/test_service.

import httpx

from sqlalchemy import select

from bridge.models import AlertStatus, AlertLog
from bridge.repository import AlertRepository
from bridge.schemas import AlertPayload
from bridge.service import AlertService
from tests.fakes import FakeOanda


def make_service(db, enabled=True, oanda=None):
    repo = AlertRepository(db)
    return AlertService(
        repo,
        allowed_symbols={"EUR_USD"},
        max_size=1000,
        trading_enabled=enabled,
        oanda=oanda or FakeOanda(),
    )


def make_payload(**overrides):
    data = {
        "passphrase": "x",
        "action": "buy",
        "symbol": "EUR_USD",
        "size": 500,
        "alert_id": "a1",
    }
    data.update(overrides)
    return AlertPayload(**data)


def test_normal_alert_is_received(db):
    service = make_service(db)
    assert service.handle_alert(make_payload()) == "received"


def test_duplicate_alert(db):
    service = make_service(db)
    service.handle_alert(make_payload())
    assert service.handle_alert(make_payload()) == "duplicate"


def test_oversized_alert_is_rejected_and_logged(db):
    service = make_service(db)
    result = service.handle_alert(make_payload(size=5000))
    assert result == "rejected"

    repo = AlertRepository(db)
    entry = repo.get_by_alert_id("a1")
    assert entry.status == AlertStatus.REJECTED
    assert entry.reason == "size_exceeds_max"

    reason = db.scalar(select(AlertLog.reason).where(AlertLog.alert_id == "a1"))
    assert reason == "size_exceeds_max"


def test_kill_switch_rejects_buy_but_not_close(db):
    service = make_service(db, enabled=False)

    buy = service.handle_alert(make_payload(action="buy", alert_id="a1"))
    close = service.handle_alert(make_payload(action="close", alert_id="a2"))

    assert buy == "rejected"
    assert close == "received"

    reason = db.scalar(select(AlertLog.reason).where(AlertLog.alert_id == "a1"))
    assert reason == "kill_switch"

def test_buy_sends_positive_units_and_marks_executed(db):
    payload = AlertPayload(passphrase="x", action="buy", symbol="EUR_USD", size=500, alert_id="a1")
    fake = FakeOanda(result={"orderFillTransaction": {"id": "5"}})
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)      # records the row
    service.execute_alert(payload)
    assert fake.calls == [("place_order", "EUR_USD", 500)]
    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.EXECUTED

def test_close_calls_close_position_and_marks_executed(db):
    payload = AlertPayload(passphrase="x", action="close", symbol="EUR_USD", size=500, alert_id="a1")
    fake = FakeOanda(result={"longOrderFillTransaction": {"id": "7"}})
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    assert fake.calls == [("close_position", "EUR_USD")]
    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.EXECUTED

def test_close_with_no_position_is_executed_with_reason(db):
    payload = AlertPayload(passphrase="x", action="close", symbol="EUR_USD", size=500, alert_id="a1")
    fake = FakeOanda(result={"status": "no_position"})
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    assert fake.calls == [("close_position", "EUR_USD")]
    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.reason == "no_position"
    assert row.status == AlertStatus.EXECUTED

def test_sell_sends_negative_units_and_marks_executed(db):
    payload = make_payload(action="sell")
    fake = FakeOanda(result={"orderFillTransaction": {"id": "6"}})
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    assert fake.calls == [("place_order", "EUR_USD", -500)]
    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.EXECUTED

def test_oanda_timeout_marks_failed_without_raising(db):
    payload = make_payload()
    fake = FakeOanda(error=httpx.ConnectTimeout("x"))
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.FAILED
    assert row.reason.startswith("oanda_error")

def test_cancelled_order_is_marked_failed(db):
    payload = make_payload()
    fake = FakeOanda(result={"orderCreateTransaction": {}, "orderCancelTransaction": {}})
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.FAILED
    assert row.reason == "not_filled"

def test_unexpected_error_marks_failed_with_internal_error(db):
    payload = make_payload()
    fake = FakeOanda(error=ValueError("both sides open"))
    service = make_service(db, oanda=fake)
    service.handle_alert(payload)
    service.execute_alert(payload)

    row = db.execute(select(AlertLog).where(AlertLog.alert_id == "a1")).scalar_one()
    assert row.status == AlertStatus.FAILED
    assert row.reason == "internal_error: ValueError"
