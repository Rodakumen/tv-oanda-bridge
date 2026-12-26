import hmac

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from oanda.oanda_client import OandaClient
from sqlalchemy.orm import Session

from bridge.database import get_db, SessionLocal
from bridge.repository import AlertRepository
from bridge.schemas import AlertPayload
from bridge.service import AlertService
from config import settings

router = APIRouter()


def get_repository(db: Session = Depends(get_db)) -> AlertRepository:
    return AlertRepository(db)


def get_service(repo: AlertRepository = Depends(get_repository)) -> AlertService:
    return AlertService(repo,settings.ALLOWED_SYMBOLS,settings.MAX_ORDER_SIZE,settings.TRADING_ENABLED)

def get_executor():
    return run_execution

@router.post("/webhook/tradingview")
def tradingview_webhook(
    payload: AlertPayload,
    background_tasks: BackgroundTasks,
    service: AlertService = Depends(get_service),
    executor = Depends(get_executor)
):
    expected = settings.WEBHOOK_PASSPHRASE.get_secret_value().encode()
    received = payload.passphrase.encode()
    if not hmac.compare_digest(expected, received):
        raise HTTPException(status_code=401, detail="Invalid passphrase")

    result = service.handle_alert(payload)
    if result == "received":
        background_tasks.add_task(executor, payload)
    return {"status": result}

def run_execution(payload):
    db = SessionLocal()
    oanda = None
    try:
        repo = AlertRepository(db)
        oanda = OandaClient(
            token=settings.OANDA_TOKEN.get_secret_value(),
            account_id=settings.ACCOUNT_ID,
        )
        service = AlertService(
            repo,
            allowed_symbols=settings.ALLOWED_SYMBOLS,
            max_size=settings.MAX_ORDER_SIZE,
            trading_enabled=settings.TRADING_ENABLED,
            oanda=oanda,
        )
        service.execute_alert(payload)
    finally:
        db.close()
        if oanda is not None:
            oanda.close()