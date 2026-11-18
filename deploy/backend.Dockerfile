FROM python:3.12-slim

WORKDIR /app

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
# 预置数据集（config 默认 preset_dataset_dir=../docs/...，容器 cwd=/app → 解析为 /docs）
COPY docs/aiops_test_assets_v1 /docs/aiops_test_assets_v1

EXPOSE 8000
CMD ["uvicorn", "aiops_platform.main:app", "--host", "0.0.0.0", "--port", "8000"]
