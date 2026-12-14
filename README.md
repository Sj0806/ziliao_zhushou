# 资料整合助手

安装依赖后，按下表配置环境变量，再运行 `python main.py` 启动。

```sh
pip install -r requirements.txt
```

| 环境变量 | 用途 |
| --- | --- |
| `LLM_BASE_URL` | 模型服务的基础 URL |
| `MINIO_ENDPOINT` | MinIO 主机和端口，默认 `localhost:9000` |
| `MINIO_ACCESS_KEY`、`MINIO_SECRET_KEY` | MinIO 访问凭据 |
| `MINIO_SECURE` | 使用 HTTPS 时设为 `true` |
| `MINIO_BUCKET` | MinIO 默认存储桶，默认 `documents` |
| `OSS_KEY_ID`、`OSS_KEY_SECRET`、`OSS_BUCKET_NAME`、`OSS_ENDPOINT` | 使用 OSS 时配置的访问凭据、存储桶和服务地址 |
