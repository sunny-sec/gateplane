# GatePlane 企业私有化容器镜像（Python 控制面与数据面）
FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README_CN.md ./
COPY src ./src

# 安装最小运行时依赖（生产镜像不含 pytest 开发依赖）
RUN pip install --no-cache-dir .

ENV GATEPLANE_HOST=0.0.0.0 \
    GATEPLANE_PORT=8900 \
    GATEPLANE_SIM_HOST=127.0.0.1 \
    GATEPLANE_SIM_PORT=8901 \
    GATEPLANE_DATA_DIR=/app/data

EXPOSE 8900 8901
CMD ["python", "-m", "gateplane", "--with-sim"]
