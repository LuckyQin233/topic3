"""课堂医护只读入口。密钥通过启动环境配置，读申请只取允许展示的列。"""

import secrets
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .business import connect

router = APIRouter()
bearer = HTTPBearer(auto_error=False)


def clinician_identity(request: Request, auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
    key = request.app.state.clinician_key
    if not key:
        raise HTTPException(503, "请先在启动环境设置医护演示口令。")
    if not auth or not secrets.compare_digest(auth.credentials.encode(), key.encode()):
        raise HTTPException(401, "请核对医护演示口令。", headers={"WWW-Authenticate": "Bearer"})
    return request.app.state.clinician


@router.get("/api/clinician/followups")
def inbox(request: Request, response: Response, actor: str = Depends(clinician_identity)):
    response.headers["Cache-Control"] = "no-store"
    with closing(connect(request.app.state.db)) as db:
        # 医护只能看负责居民的本人号源，私有摘要表不参与查询。
        rows = db.execute(
            """SELECT f.id, f.status, s.starts_at, u.display_name AS resident, f.shared_summary
               FROM followups AS f
               JOIN residents AS r ON r.id=f.resident_id
               JOIN users AS u ON u.id=r.id
               JOIN slots AS s ON s.id=f.slot_id
               JOIN users AS doctor ON doctor.id=s.clinician_id
               WHERE r.clinician_id=? AND s.clinician_id=? AND doctor.role='clinician'
                 AND f.status!='cancelled' ORDER BY s.starts_at, f.id""",
            (actor, actor),
        ).fetchall()
        return {"visits": [dict(row) for row in rows]}
