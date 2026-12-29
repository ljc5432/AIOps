ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

WORKDIR /app

# 锁定的完整依赖（含传递依赖），保证构建可复现
COPY backend/requirements.lock ./requirements.lock

ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
ARG TORCH_VERSION=2.15.0

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=180 \
    PIP_RETRIES=10

# 先装 CPU 版 torch：PyPI 默认 wheel 带 CUDA 栈（约 2GB），本服务用不到 GPU。
# PyTorch CPU 源同时提供 torch 的依赖，故只指定该 index；随后 lock 中的 torch==x.y.z 视为已满足。
RUN pip install --no-cache-dir --index-url ${TORCH_INDEX_URL} torch==${TORCH_VERSION} \
    && python -c "import torch, sys; print('torch', torch.__version__); sys.exit(0 if '+cpu' in torch.__version__ else 1)"

# 安装其余锁定依赖；若镜像源缺包/网络抖动，可覆盖 PIP_INDEX_URL 重试
RUN pip install --no-cache-dir -i ${PIP_INDEX_URL} -r requirements.lock

COPY backend/ ./
# 预置数据集（config 默认 preset_dataset_dir=../docs/...，容器 cwd=/app → 解析为 /docs）
COPY docs/aiops_test_assets_v1 /docs/aiops_test_assets_v1

EXPOSE 8000
CMD ["uvicorn", "aiops_platform.main:app", "--host", "0.0.0.0", "--port", "8000"]
