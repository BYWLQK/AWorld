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
OPENAI_API_KEY=${AWORLD_OPENAI_API_KEY}
OPENAI_BASE_URL=${AWORLD_OPENAI_BASE_URL}
OPENAI_MODEL=${AWORLD_OPENAI_MODEL}
EOF

cat .env

aworld-cli serve --http
