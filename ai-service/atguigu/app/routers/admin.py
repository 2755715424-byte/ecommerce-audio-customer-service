from typing import Any

from fastapi import APIRouter, UploadFile, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from atguigu.app.dependencies import AdminDep, AdminServiceDep

router = APIRouter(prefix="/api/v1", tags=["管理员端对应的路由"])


class FaqInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    question: str = Field(min_length=2, max_length=300)
    answer: str = Field(min_length=2, max_length=10000)
    keywords: list[str] = Field(default_factory=list, max_length=30)
    category: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=2, max_length=200)
    enabled: bool = True
    is_demo: bool = False


@router.get('/faqs')
async def list_faqs(_: AdminDep, service: AdminServiceDep):
    return await service.list_faqs()


@router.post('/faqs', status_code=201)
async def create_faq(body: FaqInput, _: AdminDep, service: AdminServiceDep):
    return await service.save_faq(body.model_dump())


@router.put('/faqs/{faq_id}')
async def update_faq(faq_id: str, body: FaqInput, _: AdminDep, service: AdminServiceDep):
    return await service.save_faq(body.model_dump(), faq_id)


@router.post("/knowledge/upload")
async def upload_knowledge_endpoint(_: AdminDep,
                                    file: UploadFile,
                                    service: AdminServiceDep) -> dict[str, Any]:
    file_bytes = await file.read()
    if len(file_bytes) > 15 * 1024 * 1024:
        raise HTTPException(413, '文档请控制在 15 MB 内')
    chunks = await service.upload_knowledge(file.filename, file_bytes)
    return {"file_name": file.filename, "chunks": chunks}


@router.get("/knowledge")
async def list_knowledge_endpoint(_: AdminDep,
                                  service: AdminServiceDep) -> list[dict[str, Any]]:
    return await service.list_knowledge()


@router.get("/admin/metrics")
async def get_metric_endpoint(_: AdminDep,
                              service: AdminServiceDep) -> dict[str, Any]:
    return await service.get_metric()


@router.get("/runs")
async def get_metric_runs_endpoint(_: AdminDep,
                                   service: AdminServiceDep) -> list[dict[str, Any]]:
    return await service.get_metric_runs()


# http://47.99.140.26:8080/ai/api/v1/runs/trace_7e9ed7a654674478a37cf35a602516d8

@router.get("/runs/{trace_id}")
async def get_traces_detail_endpoint(
        trace_id: str,
        _: AdminDep,
        service: AdminServiceDep) -> dict[str, Any]:
    return await service.get_traces_detail(trace_id)
