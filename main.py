import os
import logging
from logging.handlers import RotatingFileHandler
from fastapi import FastAPI, File, UploadFile, Body
from pydantic import BaseModel
from typing import Any, Optional, List, Dict

from server.api import download_file_api, process_template_api

# 日志配置：同时输出到控制台和文件（按大小轮转，单文件10MB，保留5个备份）
_log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
os.makedirs(_log_dir, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            os.path.join(_log_dir, "app.log"),
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        ),
    ],
    force=True,
)
logger = logging.getLogger(__name__)

class BaseResponse(BaseModel):
    status: int = 200
    message: str = "success"
    data: Optional[Any] = None

def mount_app_routes(app: FastAPI, run_mode: str = None):
    app.get(
        "/",
        response_model=BaseResponse,
        summary="服务健康检查"
    )(lambda: BaseResponse(message="service is running"))

    app.post(
        "/file/download_file_api",
        tags=["file"],
        summary="html转word"
    )(download_file_api)

    app.post(
        "/template/process",
        tags=["template"],
        summary="模板文件处理 - 根据参考文件和知识库填充模板"
    )(process_template_api)

def create_app(run_mode: str = None) -> FastAPI:
    app = FastAPI(
        title="资料整合助手 Service API",
        description="支持模板文件上传、参考文件解析和内容自动填充的 FastAPI 服务",
        version="1.0.0"
    )
    mount_app_routes(app, run_mode)
    return app

app = create_app()
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8082,
        reload=False
    )