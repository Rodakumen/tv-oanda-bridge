# bridge/service.py
import httpx
from bridge.models import AlertStatus
from bridge.repository import AlertRepository
from bridge.schemas import AlertPayload, Action
from oanda.helpers import to_units, was_filled
from risk.rules import check_rules
from tests.fakes import FakeOanda


class AlertService:
    def __init__(self, repo: AlertRepository, allowed_symbols: set[str], max_size: int, trading_enabled: bool, oanda: FakeOanda):
        self.oanda = oanda
        self.repo = repo
        self.allowed_symbols = allowed_symbols
        self.max_size = max_size
        self.trading_enabled = trading_enabled

    def handle_alert(self, payload: AlertPayload) -> str:
        """Return "duplicate", "rejected" or "received"."""
        is_new = self.repo.record_alert(
            alert_id=payload.alert_id,
            action=payload.action.value,
            symbol=payload.symbol,
            size=payload.size,
        )
        if not is_new:
            return "duplicate"

        reason = check_rules(
            payload.action.value,
            payload.symbol,
            payload.size,
            self.allowed_symbols,
            self.max_size,
            self.trading_enabled,
        )
        if reason is not None:
            self.repo.update_status(payload.alert_id, AlertStatus.REJECTED, reason)
            return "rejected"

        return "received"

    def execute_alert(self, payload):
        try:
            if payload.action == Action.CLOSE:
                result = self.oanda.close_position(payload.symbol)
            else:
                units = to_units(payload.action.value, payload.size)
                result = self.oanda.place_order(payload.symbol, units)
        except httpx.HTTPError as e:
            self.repo.update_status(payload.alert_id, AlertStatus.FAILED, f"oanda_error: {type(e).__name__}")
            return None

        if was_filled(result):
            self.repo.update_status(payload.alert_id, AlertStatus.EXECUTED)
            return None
        if result == {"status": "no_position"}:
            self.repo.update_status(payload.alert_id, AlertStatus.EXECUTED, "no_position")
            return None

        self.repo.update_status(payload.alert_id, AlertStatus.FAILED, "not_filled")
