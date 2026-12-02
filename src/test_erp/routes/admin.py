"""Development-only administrative routes for test data reset."""
import ipaddress
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request

from ..models import Base
from ..seed import reset_database


router = APIRouter(prefix="/api/test", tags=["test-admin"])


def _is_loopback_request(request: Request) -> bool:
    client_host = request.client.host if request.client is not None else None
    try:
        if client_host is None or not ipaddress.ip_address(client_host).is_loopback:
            return False
        host_header = request.headers.get("host", "")
        parsed_host = urlsplit(f"//{host_header}")
        hostname = parsed_host.hostname
        if not hostname or parsed_host.username is not None or parsed_host.password is not None:
            return False
        return hostname.lower() == "localhost" or ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


@router.post("/reset")
def reset_test_data(request: Request) -> dict:
    if not _is_loopback_request(request):
        raise HTTPException(status_code=403, detail="Reset is limited to loopback requests")
    engine = request.app.state.engine
    Base.metadata.create_all(engine)
    with request.app.state.session_factory() as session:
        try:
            reset_database(session)
        except Exception:
            session.rollback()
            raise HTTPException(status_code=500, detail="Test data reset failed") from None
    return {"code": 200, "message": "success", "data": {"reset": True}}
