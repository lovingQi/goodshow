"""单面试跑端点（调试 / 前端按面取数）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from invest_agent.api.deps import verify_api_key
from invest_agent.faces.base import FaceContext, FaceTarget
from invest_agent.faces.registry import available_faces, get_face
from invest_agent.schemas.faces import FaceResultOut, FaceRunRequest

router = APIRouter()


@router.get("/faces", dependencies=[Depends(verify_api_key)])
def list_faces() -> dict:
    """已实现的面 key 列表。"""
    return {"faces": available_faces()}


@router.post(
    "/faces/{face_key}/run",
    response_model=FaceResultOut,
    dependencies=[Depends(verify_api_key)],
)
def run_face(face_key: str, req: FaceRunRequest) -> FaceResultOut:
    face = get_face(face_key)
    if face is None:
        raise HTTPException(status_code=404, detail=f"面未实现或不存在：{face_key}")
    target = FaceTarget(
        level=req.level,
        code=req.code,
        name=req.name,
        industry=req.industry,
        market=req.market,
    )
    context = FaceContext(time_window=req.time_window)
    result = face.safe_run(target, context)
    return FaceResultOut(**result.to_dict())
