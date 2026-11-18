from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend.core.config import settings as app_settings
from backend.core.http_security import cookie_secure_for
from backend.core.rate_limit import check_rate_limit, reset_rate_limit
from backend.core.security import MasterPasswordService
from backend.core.session import session_manager, KIND_WEB
from backend.dependencies import get_current_user, get_db_repo
from backend.models import AppSettings
from backend.repositories import DatabaseRepository
from backend.schemas.main_router_schema import StatusResponse, UnlockRequest
from backend.schemas.response_schema import SuccessResponse

router = APIRouter(prefix="/web")


@router.post("/auth/unlock")
async def web_unlock(
    request: Request,
    response: Response,
    payload: UnlockRequest,
    db_repo: DatabaseRepository = Depends(get_db_repo),
) -> SuccessResponse:
    """Разблокировка браузерной сессии по мастер-паролю, без TG initData."""
    check_rate_limit(request)

    settings = await db_repo.get(AppSettings, filters={"id": app_settings.app.admin_id})
    if not settings:
        raise HTTPException(
            status_code=500, detail="Application settings not initialized"
        )

    if not MasterPasswordService().verify_password(
        payload.master_password, settings.master_password_hash
    ):
        raise HTTPException(status_code=403, detail="Wrong password")

    token = session_manager.create_browser_session(
        app_settings.tg.user_id, payload.master_password
    )
    reset_rate_limit(request)
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="strict",
        secure=cookie_secure_for(
            request.url.scheme, request.headers.get("x-forwarded-proto")
        ),
        path="/",
        # Не session_ttl_web: при заданном жёстком пределе cookie не должна
        # переживать серверную сессию.
        max_age=app_settings.app.web_cookie_max_age,
    )
    return SuccessResponse()


@router.get("/auth/status")
async def web_status(user: dict = Depends(get_current_user)) -> StatusResponse:
    """Проверка валидности сессии."""
    return StatusResponse(
        user_id=user["id"], is_unlocked=session_manager.is_active(user["id"], KIND_WEB)
    )


@router.post("/auth/logout")
async def web_logout(
    request: Request,
    response: Response,
    user: dict = Depends(get_current_user),
) -> SuccessResponse:
    """Завершение браузерной сессии."""
    session_manager.close_session(user["id"], KIND_WEB)
    # Атрибуты повторяют set_cookie: иначе по http браузер отклонит
    # Set-Cookie с Secure и удаляющая cookie не применится.
    response.delete_cookie(
        key="session_token",
        path="/",
        httponly=True,
        samesite="strict",
        secure=cookie_secure_for(
            request.url.scheme, request.headers.get("x-forwarded-proto")
        ),
    )
    return SuccessResponse()
