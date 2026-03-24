#!/bin/bash
APP_PATH="/app/aworld"
cd ${APP_PATH} || exit
python3 -m venv ${APP_PATH}/.venv
source ${APP_PATH}/.venv/bin/activate
which python
which pip

pip config set global.index-url https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
pip install -e . && cd aworld-cli && pip install -e .

mkdir -p ${APP_PATH}/work && cd ${APP_PATH}/work || exit
touch .env
cat > .env << EOF
LLM_BASE_URL=http://kspmas-internal.sdns.ksyun.com/v1/
LLM_API_KEY=2f9d23b5-467c-4e07-890c-c0b0e4152556
LLM_MODEL_NAME=kimi-k2-thinking-turbo
EOF
cat .env
aworld-cli serve --http
