from minio import Minio
from minio.error import S3Error
import base64
import os
from datetime import datetime
# from configs import MINIO_SH,MINIO_BUCKET
# 配置MinIO连接信息
import logging

logger = logging.getLogger(__name__)

MINIO_SH = {
    'endpoint': os.getenv("MINIO_ENDPOINT", "localhost:9000"),
    'access_key': os.getenv("MINIO_ACCESS_KEY"),
    'secret_key': os.getenv("MINIO_SECRET_KEY"),
    'secure': os.getenv("MINIO_SECURE", "false").lower() == "true",
}
MINIO_BUCKET = [os.getenv("MINIO_BUCKET", "documents")]

# 初始化MinIO客户端
client = Minio(
    MINIO_SH['endpoint'],
    access_key=MINIO_SH['access_key'],
    secret_key=MINIO_SH['secret_key'],
    secure=MINIO_SH['secure']
)
def content_test():
    # 检查连接是否成功
    try:
        # 列出所有存储桶来验证连接
        buckets = client.list_buckets()
        logger.info("成功连接到MinIO服务器，现有存储桶：")
        for bucket in buckets:
            logger.info(f"- {bucket.name}")
    except S3Error as err:
        logger.error(f"连接MinIO服务器失败: {err}", exc_info=True)

def upload_file(file_path, object_name, bucket_name):
    # file_path = "/root/lct/1.png"  # 本地文件路径
    # object_name = "1.png"              # 存储在MinIO中的名称
    # bucket_name = "doc-jpg"

    try:
        client.fput_object(bucket_name, object_name, file_path)
        logger.info(f"文件 {object_name} 上传成功")
    except S3Error as err:
        logger.error(f"上传文件minio失败: {err}", exc_info=True)

def download_file(object_name, download_path='', bucket_name = MINIO_BUCKET[0]):
    # bucket_name = "doc-jpg"  # 存储桶名称
    # object_name = "1.png"  # 存储在MinIO中的名称
    # download_path = "/path/to/save/file.txt"  # 本地保存路径
    try:
        # client.fget_object(bucket_name, object_name, download_path)

        # print(f"文件 {object_name} 下载成功")
        from io import BytesIO
        file_data = BytesIO()
        
        # Get the object and write to BytesIO
        response = client.get_object(bucket_name, object_name)
        for data in response.stream(32 * 1024):
            file_data.write(data)
        
        logger.info(f"文件 {object_name} 下载成功")
        return file_data.getvalue()
    except S3Error as err:
        logger.error(f"minio下载文件失败: {err}", exc_info=True)

def download_file_path(object_name: str, download_path: str, bucket_name: str = MINIO_BUCKET[0]) -> bool:
    """
    从MinIO下载文件
    
    Args:
        object_name: 存储在MinIO中的对象名称
        download_path: 本地保存路径
        bucket_name: 存储桶名称，默认为"doc-jpg"
        
    Returns:
        bool: 下载是否成功
    """
    try:
        client.fget_object(bucket_name, object_name, download_path)
        logger.info(f"文件 {object_name} 下载成功")
        return True
    except S3Error as err:
        logger.error(f"minio下载文件失败: {err}", exc_info=True)
        return False

def download_and_encode_to_base64(object_name, bucket_name=MINIO_BUCKET[0]):
    """
    下载图片并转换为Base64编码
    
    Args:
        object_name: 存储在MinIO中的文件名
        bucket_name: 存储桶名称（默认为"doc-jpg"）
        
    Returns:
        Base64编码的图片字符串，格式为"data:image/[ext];base64,..."
        如果失败则返回None
    """
    try:
        # 临时文件路径（或使用内存存储）
        temp_path = f"/tmp/{object_name}"
        
        # 下载文件
        client.fget_object(bucket_name, object_name, temp_path)
        logger.info(f"文件 {object_name} 下载成功")
        
        # 读取文件内容
        with open(temp_path, "rb") as image_file:
            image_bytes = image_file.read()
        
        # 获取文件扩展名
        file_ext = object_name.split('.')[-1].lower()
        
        # 编码为Base64
        base64_str = base64.b64encode(image_bytes).decode('utf-8')
        
        # 返回完整的数据URI
        return f"data:image/{file_ext};base64,{base64_str}"
        
    except S3Error as err:
        logger.error(f"minio下载图片失败: {err}", exc_info=True)
        return None
    except Exception as e:
        logger.error(f"minio处理图片时出错: {e}", exc_info=True)
        return None

def get_file_url(bucket_name, object_name):
    # bucket_name = "doc-jpg"  # 存储桶名称
    # object_name = "1.png"  # 存储在MinIO中的名称
    from datetime import timedelta

    try:
        url = client.presigned_get_object(
            bucket_name,
            object_name,
            expires=timedelta(days=7)  # 链接有效期7天
        )
        logger.info(f"文件临时访问链接: {url}")
    except Exception as err:
        logger.error(f"生成链接失败: {err}", exc_info=True)

def upload_to_minio(local_file_path, bucket_name="bam", object_name=None):
    """
    上传文件到MinIO并返回下载地址

    :param local_file_path: 本地文件路径
    :param bucket_name: MinIO存储桶名称
    :param object_name: MinIO中存储的对象名称
    :return: 文件的下载URL
    """

    # --- 1. 安全检查：确保本地文件存在且不为空 ---
    if not os.path.exists(local_file_path):
        raise FileNotFoundError(f"本地文件未找到: {local_file_path}")
    
    file_size = os.path.getsize(local_file_path)
    if file_size == 0:
        # 抛出异常，阻止上传空文件
        raise ValueError(f"生成的文件大小为 0KB，生成失败: {local_file_path}")
    
    # 如果未指定对象名称，使用本地文件名加上时间戳
    if object_name is None:
        filename = os.path.basename(local_file_path)
        name, ext = os.path.splitext(filename)
        # timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        object_name = f"{name}{ext}"
        object_name = f"/workflow_tempfile/zthl/output/{object_name}"
        object_file_name=os.path.basename(object_name)
    upload_file(local_file_path, object_name, bucket_name)
    download_url = upload_file_to_oss(local_file_path)
    logger.info(f"文件 {local_file_path} 上传到MinIO成功")
    # 生成文件的下载URL（有效期7天）:cite[1]:cite[4]

    #     bucket_name,
    #     object_name,
    #     expires=datetime.timedelta(days=7)
    # )
    
    # print(f"文件 {local_file_path} 的下载URL为: {download_url}")
    
    return download_url,object_file_name

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import os
import uuid
import shutil  # 导入用于删除文件夹的包
import re
import requests
import json
import oss2
import dashscope
import fitz  # 导入 PyMuPDF
from PyPDF2 import PdfReader, PdfWriter
from minio_tool import upload_file

# 阿里云oss配置
OSS_KEY_ID = os.getenv("OSS_KEY_ID")
OSS_KEY_SECRET = os.getenv("OSS_KEY_SECRET")
OSS_BUCKET_NAME = os.getenv("OSS_BUCKET_NAME")
OSS_ENDPOINT = os.getenv("OSS_ENDPOINT")

def upload_file_to_oss(local_file_path, oss_file_name=None):
    """简单版：上传文件到阿里云OSS"""
    auth = oss2.Auth(OSS_KEY_ID, OSS_KEY_SECRET)
    bucket = oss2.Bucket(auth, f'https://{OSS_ENDPOINT}', OSS_BUCKET_NAME)
    
    # 【优化】如果没有指定OSS文件名，增加UUID防同名文件互相覆盖
    if oss_file_name is None:
        oss_file_name = f"{uuid.uuid4().hex[:8]}_{os.path.basename(local_file_path)}"
    
    with open(local_file_path, 'rb') as fileobj:
        result = bucket.put_object(oss_file_name, fileobj)
    
    if result.status == 200:
        bucket.put_object_acl(oss_file_name, oss2.OBJECT_ACL_PUBLIC_READ)
        logger.info(f"文件权限已设置为：公共读")
        file_url = f"https://{OSS_BUCKET_NAME}.{OSS_ENDPOINT}/{oss_file_name}"
        logger.info(f"上传成功！URL: {file_url}")
        return file_url
    else:
        logger.error(f"上传失败，状态码: {result.status}")
        return None
    
if __name__ == "__main__":
    file_path = "/root/zmn/dataset/谢伟-求职简历.pdf"  # 本地文件路径
    object_name = "谢伟-求职简历.pdf"              # 存储在MinIO中的名称
    bucket_name = "doc-jpg"
    upload_file(file_path, object_name, bucket_name)
    
