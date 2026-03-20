# AWorld Agents 指南

本文档包含了在 AWorld 代码库上工作的智能体编码助手的指导原则和命令。

## 项目概述

AWorld 是一个使用 Python 编写的 AI 智能体框架，支持多智能体编排、工具使用和沙箱执行。该框架支持多种智能体模式，如工作流、团队、交接和并行执行。

- **主要语言**: Python 3.11+
- **构建系统**: setuptools (setup.py) + pyproject.toml (子项目)
- **测试**: pytest
- **文档**: MkDocs

## 命令

### 安装
```bash
# 安装主包
cd /home/bywlqk/Projects/aworld-demo-01/AWorld
pip install --upgrade pip==25.0.1
python setup.py install

# 安装测试依赖
pip install pytest pytest-asyncio python-dotenv flake8
```

### 测试
```bash
# 运行所有测试
pytest tests/

# 运行特定测试文件
pytest tests/core/test_swarm_yaml_builder.py

# 运行特定测试类
pytest tests/core/test_swarm_yaml_builder.py::TestSwarmConfigValidator

# 运行特定测试方法
pytest tests/core/test_swarm_yaml_builder.py::TestSwarmConfigValidator::test_valid_workflow_config

# 使用详细输出运行测试
pytest -v tests/

# 在测试文件中运行当前文件测试
pytest __file__ -v
```

### 代码检查
```bash
# 运行 flake8（目前在 CI 中已注释，但仍然有用）
flake8 . --count --select=E9,F63,F7,F82 --show-source --statistics
flake8 . --count --exit-zero --max-complexity=10 --max-line-length=127 --statistics
```

### 文档
```bash
# 构建文档
cd readme_assets
python docs/outline.py
mv ../docs .
mkdocs build

# 部署文档
mkdocs gh-deploy --force
```

### Web UI
```bash
# 运行 Web 界面
./run-web.sh
```

## 代码风格指南

### 文件头
每个 Python 文件必须包含：
```python
# coding: utf-8
# Copyright (c) 2025 inclusionAI.
```

### 导入语句组织
按以下顺序分组导入：
1. 标准库导入
2. 第三方导入
3. 本地应用导入

示例：
```python
# 标准库
import abc
import asyncio
import json
from dataclasses import dataclass, field
from typing import Any, List, Optional

# 第三方
import pydantic
import yaml

# 本地导入
from aworld.core.agent.base import BaseAgent
from aworld.core.common import Config
```

### 类型注解
- **必须**为函数参数和返回值使用类型提示
- 使用 `Union[X, Y]` 或 `X | Y` (Python 3.10+) 表示可选类型
- 使用 `Optional[X]` 表示可空字段
- 使用 `dataclass` 为数据结构添加类型注解

示例：
```python
def process_tools(
    self,
    tools: List[Union[Tool, AsyncTool]],
    tools_conf: Config,
    mcp_servers_conf: Config,
) -> List[Tool]:
```

### 命名规范
- **类名**: PascalCase（例如 `WorkflowSwarm`, `AgentResult`）
- **函数/方法**: snake_case（例如 `build_swarm_from_yaml`, `parse_output`）
- **变量**: snake_case（例如 `agent_id`, `task_status`）
- **常量**: UPPER_SNAKE_CASE（例如 `DEFAULT_TIMEOUT`, `STREAMING_MODE`）
- **私有方法**: 以下划线开头（例如 `_parse_input`, `_validate_config`）

### 错误处理
- 抛出 `AWorldRuntimeException` 表示框架级错误
- 在适当的地方使用特定的异常类型
- 始终在异常消息中包含错误上下文
- 在抛出不严重错误之前记录警告

示例：
```python
if not agent_id:
    logger.warning("⚠️ need agent_id param.")
    raise RuntimeError("no `agent_id` param.")
```

### 日志记录
- 使用 `from aworld.logs.util import logger`
- 使用 emoji 前缀记录日志：🔍 (debug), ✅ (info), ⚠️ (warning), 🛠️ (tool), 🔧 (processing)
- 在智能体相关日志中 include agent_id: `f"[Agent:{agent_id}] message"`
- 使用 `aworld.logs.util.LOGGER_COLOR` 中的颜色常量

示例：
```python
logger.debug(
    f"🔍 [Agent:{agent_id}] Starting to parse model response, "
    f"has_tool_calls={bool(resp.tool_calls)}, content_length={len(content)}"
)
```

### 配置
- 从 `aworld.config` 使用 `Config` 和 `ConfigDict`
- 支持带有 `AWORLD_` 前缀的环境变量
- 支持 `.env` 文件加载（使用 python-dotenv）

示例：
```python
debug_mode = os.environ.get('AWORLD_DEBUG_MODE', 'false').lower() in ('true', '1', 't')
use_trace = os.environ.get('AWORLD_USE_TRACE', 'false').lower() in ('true', '1', 't')
```

### 数据类
- 对数据结构使用 `@dataclass`
- 始终为字段包含类型注解
- 对可变默认值使用 `field(default_factory=...)`

示例：
```python
@dataclass
class Task:
    id: str = field(default_factory=lambda: uuid.uuid1().hex)
    name: str = field(default_factory=lambda: uuid.uuid1().hex)
    tools: List[Union[Tool, AsyncTool]] = field(default_factory=list)
```

### 异步代码
- 对 I/O 操作使用 `async/await`
- 在适当的地方支持同步和异步接口
- 从同步上下文运行异步函数时使用 `asyncio.run()`

### 智能体开发
- 扩展 `BaseAgent` 或 `Agent` 以创建新智能体类型
- 实现必需的方法: `act()`, `reset()`
- 使用 `AgentResult` 作为返回值
- 同时支持 `Tool` 和 `AsyncTool`

### 测试
- 测试文件: `test_*.py`
- 测试类: `Test*` (CamelCase)
- 测试方法: `test_*` (snake_case, 描述性)
- 使用 pytest 固件进行设置
- 使用 `pytest.raises()` 进行异常测试
- 始终在测试中清理临时文件

示例：
```python
class TestSwarmConfigValidator:
    def test_valid_workflow_config(self):
        config = {...}
        SwarmConfigValidator.validate_config(config)
    
    def test_invalid_swarm_type(self):
        config = {...}
        with pytest.raises(AWorldRuntimeException, match="Invalid swarm type"):
            SwarmConfigValidator.validate_config(config)
```

### 文档
- 为所有公共类和方法使用文档字符串
- 遵循 Google 风格文档字符串
- 如果类型提示中没有，在文档字符串中包含类型信息
- 记录所有参数、返回值和异常

## 项目结构

```
aworld/                          # 主包
├── agents/                      # 智能体实现
├── cmd/                         # CLI 和 Web UI
├── core/                        # 核心抽象
│   ├── agent/                   # 智能体基类和集群
│   ├── context/                 # 上下文管理
│   ├── tool/                    # 工具接口
│   └── common.py               # 通用类型和枚举
├── evaluations/                 # 评估模块
├── memory/                      # 记忆系统
├── models/                      # LLM 模型接口
├── sandbox/                     # 沙箱执行
├── tools/                       # 内置工具
└── utils/                       # 工具类

tests/                          # 测试套件
├── base_test.py                # 基础测试工具
├── core/                       # 核心模块测试
└── ...

examples/                       # 示例实现
aworld-cli/                     # CLI 工具 (pyproject.toml)
aworld-skills/                  # 技能系统
```

## 子项目

多个组件拥有自己的 `pyproject.toml`:
- `aworld-cli/` - CLI 接口
- `aworld/sandbox/tool_servers/*/` - 工具服务器
- `env/env_channel/` - 环境通道

## 环境变量

常用环境变量：
- `AWORLD_DEBUG_MODE` - 启用调试模式
- `AWORLD_LOG_LEVEL` - 日志级别 (DEBUG, INFO, WARNING, ERROR)
- `AWORLD_USE_TRACE` - 启用追踪
- `LLM_API_KEY` - LLM API 密钥
- `LLM_BASE_URL` - LLM 基础 URL
- `LLM_MODEL_NAME` - LLM 模型名称

## 依赖

核心依赖包括：
- pydantic (>=2.9.2) - 数据验证
- openai (>=1.66.3) - OpenAI API
- mcp[cli] (~=1.10.1) - 模型上下文协议
- python-dotenv (>=1.0.1) - 环境管理
- kubernetes (~=32.0.1) - Kubernetes 集成
- fastapi - Web 框架
- loguru (>=0.7.3) - 日志记录
- opentelemetry - 可观测性
