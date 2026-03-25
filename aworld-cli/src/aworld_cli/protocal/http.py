import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from typing import (
    Union,
    Optional,
    Callable,
    List,
    Dict,
    Any,
    TYPE_CHECKING,
    AsyncGenerator,
)

import uvicorn
from fastapi import FastAPI, Request, Response, APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from aworld.core.context.amni import TaskInput, ApplicationContext
from aworld.core.context.amni.config import AmniConfigFactory
from .base import AppProtocol
from ..core.agent_registry import LocalAgentRegistry
from ..executors.local import LocalAgentExecutor

if TYPE_CHECKING:
    from aworld.core.context.amni.state.common import OpenAIChatCompletionForm
else:
    from aworld.core.context.amni.state.common import OpenAIChatCompletionForm


def _extract_user_message(messages: List) -> str:
    """Extract the last user message from messages list."""
    for msg in reversed(messages):
        if isinstance(msg, dict):
            role = msg.get("role", "")
            content = msg.get("content", "")
        else:
            role = getattr(msg, "role", "")
            content = getattr(msg, "content", "")

        if role == "user":
            if isinstance(content, str):
                return content
            elif isinstance(content, list):
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        return item.get("text", "")
    return ""


def _format_sse_event(data: Dict[str, Any]) -> str:
    """Format data as SSE event."""
    return f"data: {json.dumps(data)}\n\n"


def _create_stream_chunk(
    task_id: str,
    model: str,
    content: str,
    finish_reason: Optional[str] = None,
    index: int = 0,
) -> Dict[str, Any]:
    """Create a streaming chunk in OpenAI format."""
    chunk = {
        "id": f"chatcmpl-{task_id}",
        "object": "chat.completion.chunk",
        "created": int(uuid.uuid4().time_low),
        "model": model,
        "choices": [
            {
                "index": index,
                "delta": {"content": content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if finish_reason is None:
        del chunk["choices"][0]["finish_reason"]
    return chunk


async def _stream_chat_completion(
    agent, context_config, user_message: str, session_id: str, task_id: str, model: str
) -> AsyncGenerator[str, None]:
    """Generate streaming response chunks for chat completion."""
    try:
        temp_task_input = TaskInput(
            user_id="http_user",
            session_id=session_id,
            task_id=task_id,
            task_content="",
            origin_user_input="",
        )
        temp_context = await ApplicationContext.from_input(
            temp_task_input, context_config=context_config
        )

        swarm = await agent.get_swarm(temp_context)

        executor = LocalAgentExecutor(
            swarm=swarm,
            context_config=context_config,
            console=None,
            session_id=session_id,
        )

        outputs = await executor._get_stream_outputs(user_message)

        sent_chunks = False
        final_response = ""
        stream_complete = False

        async for output in outputs.stream_events():
            from aworld.output.base import ChunkOutput, MessageOutput, ToolResultOutput

            if isinstance(output, ChunkOutput):
                chunk_data = (
                    output.data
                    if hasattr(output, "data")
                    else getattr(output, "data", None)
                )
                if chunk_data:
                    content = getattr(chunk_data, "content", None) or ""
                    if content:
                        chunk = _create_stream_chunk(task_id, model, content)
                        yield _format_sse_event(chunk)
                        sent_chunks = True
                        final_response += content

            elif isinstance(output, ToolResultOutput):
                pass

            elif isinstance(output, MessageOutput):
                if hasattr(output, "response") and output.response:
                    response_text = str(output.response)
                    if response_text:
                        final_response = response_text
                        stream_complete = True

        if not stream_complete and final_response and not sent_chunks:
            chunk = _create_stream_chunk(
                task_id, model, final_response, finish_reason="stop"
            )
            yield _format_sse_event(chunk)

        if sent_chunks or final_response:
            final_chunk = _create_stream_chunk(task_id, model, "", finish_reason="stop")
            yield _format_sse_event(final_chunk)

        yield "data: [DONE]\n\n"

    except Exception as e:
        error_chunk = {"error": {"message": str(e), "type": "internal_error"}}
        yield _format_sse_event(error_chunk)


async def handle_chat_completion_local(
    form_data: OpenAIChatCompletionForm, request: Request
) -> Union[Dict[str, Any], StreamingResponse]:
    """
    Handle chat completion requests using local executor.

    Args:
        form_data: OpenAI chat completion form data
        request: FastAPI request object

    Returns:
        Chat completion response in OpenAI format, or StreamingResponse if stream=True

    Example:
        >>> from aworld.core.context.amni.state.common import OpenAIChatCompletionForm
        >>> form_data = OpenAIChatCompletionForm(
        ...     model="MyAgent",
        ...     messages=[{"role": "user", "content": "Hello"}]
        ... )
        >>> response = await handle_chat_completion_local(form_data, request)
    """
    agent = LocalAgentRegistry.get_agent(form_data.model)
    if not agent:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Agent '{form_data.model}' not found",
        )

    messages = form_data.messages or []
    if not messages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Messages cannot be empty"
        )

    user_message = _extract_user_message(messages)
    if not user_message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user message found in messages",
        )

    config = form_data.config
    user_id_in_config = None
    thread_id_in_config = None
    task_id_id_in_config = None
    if "configurable" in config:
        configurable = config["configurable"]
        if "user_id" in configurable:
            user_id_in_config = configurable["user_id"]
        if "thread_id" in configurable:
            thread_id_in_config = configurable["thread_id"]
        if "task_id" in configurable:
            task_id_id_in_config = configurable["task_id"]

    session_id = (
        request.headers.get("x-aworld-session-id")
        or thread_id_in_config
        or str(uuid.uuid4().hex)
    )
    user_id = (
        request.headers.get("x-aworld-user-id") or user_id_in_config or "http_user"
    )
    task_id = (
        request.headers.get("x-aworld-task-id")
        or task_id_id_in_config
        or str(uuid.uuid4().hex)
    )

    print(f"session_id: {session_id}")
    print(f"user_id: {user_id}")
    print(f"task_id: {task_id}")
    print(f"stream: {form_data.stream}")

    context_config = (
        agent.context_config
        if hasattr(agent, "context_config")
        else AmniConfigFactory.create()
    )

    if form_data.stream:
        return StreamingResponse(
            _stream_chat_completion(
                agent=agent,
                context_config=context_config,
                user_message=user_message,
                session_id=session_id,
                task_id=task_id,
                model=form_data.model,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Request-ID": task_id,
            },
        )

    try:
        temp_task_input = TaskInput(
            user_id=user_id,
            session_id=session_id,
            task_id=task_id,
            task_content="",
            origin_user_input="",
        )
        temp_context = await ApplicationContext.from_input(
            temp_task_input, context_config=context_config
        )

        swarm = await agent.get_swarm(temp_context)

        executor = LocalAgentExecutor(
            swarm=swarm,
            context_config=context_config,
            console=None,
            session_id=session_id,
        )

        response_content = await executor.chat(user_message)

        response = {
            "id": f"chatcmpl-{task_id}",
            "object": "chat.completion",
            "created": int(uuid.uuid4().time_low),
            "model": form_data.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": response_content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        }

        return response

    except Exception as e:
        import traceback

        error_msg = f"Error executing chat completion: {str(e)}"
        print(f"❌ {error_msg}")
        print(traceback.format_exc())
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=error_msg
        )

    # Extract user message from messages
    messages = form_data.messages or []
    if not messages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Messages cannot be empty"
        )

    # Get the last user message
    user_message = ""
    for msg in reversed(messages):
        if isinstance(msg, dict):
            role = msg.get("role", "")
            content = msg.get("content", "")
        else:
            role = getattr(msg, "role", "")
            content = getattr(msg, "content", "")

        if role == "user":
            if isinstance(content, str):
                user_message = content
            elif isinstance(content, list):
                # Extract text from content list
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        user_message = item.get("text", "")
                        break
            break

    if not user_message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No user message found in messages",
        )

    # Get session_id and user_id from headers or generate new ones
    config = form_data.config
    user_id_in_config = None
    thread_id_in_config = None
    task_id_id_in_config = None
    if "configurable" in config:
        configurable = config["configurable"]
        if "user_id" in configurable:
            user_id_in_config = configurable["user_id"]
        if "thread_id" in configurable:
            thread_id_in_config = configurable["thread_id"]
        if "task_id" in configurable:
            task_id_id_in_config = configurable["task_id"]

    session_id = (
        request.headers.get("x-aworld-session-id")
        or thread_id_in_config
        or str(uuid.uuid4().hex)
    )
    user_id = (
        request.headers.get("x-aworld-user-id") or user_id_in_config or "http_user"
    )
    task_id = (
        request.headers.get("x-aworld-task-id")
        or task_id_id_in_config
        or str(uuid.uuid4().hex)
    )

    print(f"session_id: {session_id}")
    print(f"user_id: {user_id}")
    print(f"task_id: {task_id}")

    try:
        # Get context config from agent
        context_config = (
            agent.context_config
            if hasattr(agent, "context_config")
            else AmniConfigFactory.create()
        )

        # Create temporary context to get swarm
        temp_task_input = TaskInput(
            user_id=user_id,
            session_id=session_id,
            task_id=task_id,
            task_content="",
            origin_user_input="",
        )
        temp_context = await ApplicationContext.from_input(
            temp_task_input, context_config=context_config
        )

        # Get swarm from agent
        swarm = await agent.get_swarm(temp_context)

        # Create executor
        executor = LocalAgentExecutor(
            swarm=swarm,
            context_config=context_config,
            console=None,  # No console output for HTTP API
            session_id=session_id,
        )

        # Execute chat
        response_content = await executor.chat(user_message)

        # Format response in OpenAI format
        response = {
            "id": f"chatcmpl-{task_id}",
            "object": "chat.completion",
            "created": int(uuid.uuid4().time_low),
            "model": form_data.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": response_content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 0,  # TODO: Calculate actual token usage
                "completion_tokens": 0,  # TODO: Calculate actual token usage
                "total_tokens": 0,
            },
        }

        return response

    except Exception as e:
        import traceback

        error_msg = f"Error executing chat completion: {str(e)}"
        print(f"❌ {error_msg}")
        print(traceback.format_exc())
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=error_msg
        )


def register_chat_routes(app: FastAPI) -> bool:
    """
    Register chat completion routes on a FastAPI app.
    This function is idempotent - it will skip registration if routes already exist.

    Args:
        app: FastAPI application instance

    Returns:
        True if routes were registered, False if they already existed

    Example:
        >>> app = FastAPI()
        >>> register_chat_routes(app)
        True
        >>> register_chat_routes(app)  # Second call will skip
        False
    """
    # Check if routes are already registered
    for route in app.routes:
        if hasattr(route, "path") and hasattr(route, "methods"):
            path = route.path
            methods = route.methods or set()
            if "POST" in methods and (
                "/v1/chat/completions" in path or "/chat/completions" in path
            ):
                print(f"ℹ️ Chat routes already registered at {path}, skipping...")
                return False

    # Try to register routes
    try:
        from aworld.core.context.amni.state.common import OpenAIChatCompletionForm

        chat_router = APIRouter()

        @chat_router.post("/v1/chat/completions")
        @chat_router.post("/chat/completions")
        async def handle_chat_completion(
            form_data: OpenAIChatCompletionForm, request: Request
        ):
            """
            Handle chat completion requests.
            This endpoint supports both OpenAI-compatible API and local agent execution.
            """
            return await handle_chat_completion_local(form_data, request)

        app.include_router(chat_router, tags=["chat"])
        print("✅ Chat completion routes registered successfully")
        return True
    except ImportError as e:
        # If dependencies are not available, skip chat route registration
        # This allows the app to work without chat functionality if needed
        print(f"⚠️ Failed to register chat routes (ImportError): {e}")
        import traceback

        traceback.print_exc()
        return False
    except Exception as e:
        print(f"❌ Failed to register chat routes: {e}")
        import traceback

        traceback.print_exc()
        return False


class TeamInfo(BaseModel):
    """Information about an agent."""

    name: str
    desc: Optional[str] = None
    metadata: Optional[dict] = None


@asynccontextmanager
async def default_lifespan(app: FastAPI):
    """
    Default lifespan context manager for FastAPI app.
    Logs registered agents at startup.
    """
    # Log registered agents
    agents = LocalAgentRegistry.list_agents()
    print(f"✅ Registered agents: {[a.name for a in agents]}")

    yield


def create_app(
    title: str = "AWorld Agent App",
    version: str = "0.1.0",
    lifespan: Optional[Callable[[FastAPI], any]] = None,
) -> FastAPI:
    """
    Create a FastAPI application with standard configuration.

    This function creates a FastAPI app instance that should be used with AWorldApp
    and HttpProtocol for unified lifecycle management.

    Args:
        title: Application title
        version: Application version
        lifespan: Optional lifespan context manager. If None, uses default_lifespan.

    Returns:
        Configured FastAPI application instance

    Example:
        >>> from aworldappinfra.application import AWorldApp
        >>> from aworldappinfra.protocols.http import HttpProtocol
        >>>
        >>> # HttpProtocol automatically calls create_app internally
        >>> aworld_app = AWorldApp()
        >>> aworld_app.add_protocol(HttpProtocol(title="My Agent App", host="0.0.0.0", port=8000))
        >>> aworld_app.run()
    """
    if lifespan is None:
        lifespan = default_lifespan

    app = FastAPI(title=title, version=version, lifespan=lifespan)

    @app.get("/")
    def read_root():
        return {"message": f"{title} is running!"}

    @app.get("/health")
    def health_check():
        return {"status": "ok"}

    @app.get("/agents", response_model=List[TeamInfo])
    def list_agents():
        """List available agents."""
        agents = LocalAgentRegistry.list_agents()
        return [TeamInfo(name=agent.name, desc=agent.desc) for agent in agents]

    # Debug endpoint to list all routes
    @app.get("/debug/routes")
    def debug_routes():
        """Debug endpoint to list all registered routes."""
        routes = []
        for route in app.routes:
            if hasattr(route, "path") and hasattr(route, "methods"):
                routes.append(
                    {
                        "path": route.path,
                        "methods": list(route.methods) if route.methods else [],
                        "name": getattr(route, "name", None),
                    }
                )
        return {"routes": routes}

    # Register chat completion routes
    register_chat_routes(app)

    return app


class HttpProtocol(AppProtocol):
    """
    HTTP Protocol adapter for AWorldApp using Uvicorn.
    Automatically creates FastAPI app if not provided, and registers chat completion routes.

    This protocol MUST be used with AWorldApp for unified lifecycle management.
    Do not call start()/stop() directly - use AWorldApp.run() instead.
    """

    def __init__(
        self,
        app_str: Optional[Union[str, FastAPI]] = None,
        host: str = "0.0.0.0",
        port: int = 8000,
        reload: bool = False,
        # Parameters for auto-creating FastAPI app
        title: str = "AWorld Agent App",
        version: str = "0.1.0",
        lifespan: Optional[Callable[[FastAPI], any]] = None,
        **kwargs,
    ):
        """
        Initialize HTTP Protocol.

        Args:
            app_str: Optional. Import string for the ASGI app (e.g. 'my_module:app') or FastAPI app instance.
                     If None, a FastAPI app will be automatically created using create_app().
                     Note: For reload=True, this MUST be an import string.
            host: Bind host
            port: Bind port
            reload: Enable auto-reload
            title: Application title (used when app_str is None)
            version: Application version (used when app_str is None)
            lifespan: Optional lifespan context manager (used when app_str is None)
            **kwargs: Additional arguments passed to uvicorn.Config

        Note:
            This protocol should be registered with AWorldApp, not started directly.
            Use AWorldApp.add_protocol() and AWorldApp.run() for proper lifecycle management.
        """
        # Auto-create FastAPI app if not provided
        if app_str is None:
            app_str = create_app(title=title, version=version, lifespan=lifespan)

        # If app_str is a FastAPI instance, register chat routes automatically
        if isinstance(app_str, FastAPI):
            self._register_chat_routes(app_str)

        self.config = uvicorn.Config(
            app_str, host=host, port=port, reload=reload, **kwargs
        )
        self.server = uvicorn.Server(self.config)

    def _register_chat_routes(self, app: FastAPI) -> None:
        """
        Register chat completion routes on the FastAPI app.
        Uses the shared register_chat_routes function to avoid duplication.

        Args:
            app: FastAPI application instance
        """
        register_chat_routes(app)

    async def start(self) -> None:
        """Start the Uvicorn server."""
        # Uvicorn's serve() method handles signals by default, which might conflict
        # if multiple protocols try to handle signals.
        # For multi-protocol setups, we might need to disable uvicorn's signal handling.
        await self.server.serve()

    async def stop(self) -> None:
        """Stop the Uvicorn server."""
        self.server.should_exit = True
