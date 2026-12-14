import uuid
import os
import logging
from pydantic import BaseModel
from typing import Any, Optional, List, Dict
from fastapi import UploadFile, File, Form
from server.file_summarry import process_and_convert_to_word
from server.template_processor import (
    process_template_with_references,
    extract_text_from_docx
)
from minio_tool import upload_to_minio

logger = logging.getLogger(__name__)

class BaseResponse(BaseModel):
    code: int
    msg: str
    data: Optional[Any] = None

class fileRequest(BaseModel):
    content: str = ""

def download_file_api(request: fileRequest):
    dept_content = request.content
    filename = f"/root/xjw/ziliao_zhushou/outputfile/{uuid.uuid4()}.docx"
    try:
        url, filename_ = process_and_convert_to_word(dept_content, filename)
        logger.info(f"地址信息：{url}")
        return {"code": 200, "msg": "success", "doc_url": url, "filename": filename_}
    except Exception as e:
        return {"code": 500, "msg": f"报错{e}", "doc_url": "", "filename": ""}

async def process_template_api(
    template_file: UploadFile = File(...),
    reference_files: List[UploadFile] = File(None),
    knowledge_base: str = Form(None)
):
    temp_dir = "/root/xjw/ziliao_zhushou/tmp"
    os.makedirs(temp_dir, exist_ok=True)
    
    try:
        template_path = os.path.join(temp_dir, f"template_{uuid.uuid4()}.docx")
        with open(template_path, "wb") as f:
            f.write(await template_file.read())
        
        reference_texts = []
        if reference_files:
            for ref_file in reference_files:
                ref_path = os.path.join(temp_dir, f"ref_{uuid.uuid4()}.docx")
                with open(ref_path, "wb") as f:
                    f.write(await ref_file.read())
                text = extract_text_from_docx(ref_path)
                reference_texts.append(text)
                os.remove(ref_path)
        
        result = process_template_with_references(
            template_path=template_path,
            reference_texts=reference_texts,
            knowledge_base=knowledge_base
        )
        
        download_url, filename_ = upload_to_minio(local_file_path=result['output_path'])
        
        os.remove(template_path)
        os.remove(result['output_path'])
        
        return {
            "code": 200,
            "msg": "success",
            "doc_url": download_url,
            "filename": filename_,
            "filled": result['filled'],
            "missing_items": result['missing_items']
        }
    
    except Exception as e:
        return {"code": 500, "msg": f"处理失败: {str(e)}", "doc_url": "", "filename": ""}