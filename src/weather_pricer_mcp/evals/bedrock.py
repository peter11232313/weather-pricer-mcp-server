"""Claude on Amazon Bedrock through the official SDK (spec 002 "Model access").

The only evals module that imports ``anthropic`` (the optional ``[evals]`` extra). It uses
``AsyncAnthropicBedrockMantle`` (the Messages API on Bedrock; DEVELOPMENT-LOG 3.7). Requests carry
adaptive thinking and an explicit effort, never ``temperature``, ``top_p`` or ``top_k``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx2
from anthropic import AsyncAnthropicBedrockMantle

from weather_pricer_mcp.evals.errors import EvalConfigError
from weather_pricer_mcp.evals.model import ModelRequest, ModelResponse

BEDROCK_API_KEY_VARS = ("AWS_BEARER_TOKEN_BEDROCK", "ANTHROPIC_AWS_API_KEY")
MAX_RETRIES = 4
"""SDK retries (429, 5xx, connection errors), with its own backoff; Bedrock throttles bursts."""


@dataclass(frozen=True)
class BedrockSettings:
    """Where and as whom the run calls Bedrock.

    Attributes:
        region: The AWS region (``AWS_REGION`` or ``AWS_DEFAULT_REGION``).
        profile: The AWS profile (``AWS_PROFILE``), or None for the default chain.
    """

    region: str
    profile: str | None


def bedrock_preflight(env: Mapping[str, str]) -> BedrockSettings:
    """Checks the region and credentials before any case runs.

    The SDK finds missing credentials only at the first request, so this resolves them itself:
    a Bedrock API key (``AWS_BEARER_TOKEN_BEDROCK``), or the standard AWS chain (environment,
    ``AWS_PROFILE`` and the shared files, SSO, instance roles) through botocore.

    Args:
        env: The environment (usually ``os.environ``).

    Returns:
        The settings.

    Raises:
        EvalConfigError: No region, an unknown profile, or no credentials; the message names what
            to set.
    """
    region = env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION")
    if not region:
        raise EvalConfigError(
            "AWS_REGION is not set: set it to a Bedrock region that offers both models"
        )
    profile = env.get("AWS_PROFILE") or None
    if any(env.get(var) for var in BEDROCK_API_KEY_VARS):
        return BedrockSettings(region=region, profile=profile)

    import botocore.session  # type: ignore[import-untyped]
    from botocore.exceptions import BotoCoreError  # type: ignore[import-untyped]

    try:
        credentials = botocore.session.Session(profile=profile).get_credentials()
    except BotoCoreError as e:
        raise EvalConfigError(f"AWS credentials could not be loaded ({profile=}): {e}") from e
    if credentials is None:
        raise EvalConfigError(
            "no AWS credentials found: set AWS_PROFILE (aws configure / aws sso login), "
            "AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, or AWS_BEARER_TOKEN_BEDROCK"
        )
    return BedrockSettings(region=region, profile=profile)


def build_message_params(req: ModelRequest) -> dict[str, Any]:
    """The Messages API parameters for ``req`` (pure).

    Args:
        req: The request.

    Returns:
        Keyword arguments for ``messages.create``: adaptive thinking, ``output_config.effort``,
        ``output_config.format`` when a schema is given, tools only when there are some; no
        sampling parameters and no ``tool_choice``. ``req.thinking`` is ignored: adaptive
        thinking stays on (spec 004 amendment B, owner's choice).
    """
    output_config: dict[str, Any] = {"effort": req.effort}
    if req.output_schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": req.output_schema}
    params: dict[str, Any] = {
        "model": req.model,
        "max_tokens": req.max_tokens,
        "system": req.system,
        "messages": req.messages,
        "thinking": {"type": "adaptive"},
        "output_config": output_config,
    }
    if req.tools:
        params["tools"] = req.tools
    return params


class BedrockModelClient:
    """A `ModelClient` for Claude on Amazon Bedrock."""

    def __init__(
        self,
        region: str,
        *,
        http_client: httpx2.AsyncClient | None = None,
        aws_profile: str | None = None,
        aws_access_key: str | None = None,
        aws_secret_key: str | None = None,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        """Creates the client; credentials come from the AWS chain unless given.

        Args:
            region: The AWS region.
            http_client: An ``httpx2.AsyncClient`` to use (tests pass a mock transport).
            aws_profile: An AWS profile name.
            aws_access_key: A static access key (tests only).
            aws_secret_key: A static secret key (tests only).
            max_retries: SDK retries on throttling and server errors.
        """
        self._client = AsyncAnthropicBedrockMantle(
            aws_region=region,
            aws_profile=aws_profile,
            aws_access_key=aws_access_key,
            aws_secret_key=aws_secret_key,
            http_client=http_client,
            max_retries=max_retries,
        )

    async def create(self, req: ModelRequest) -> ModelResponse:
        """Sends ``req``; a ``refusal`` stop reason is returned, not raised.

        Args:
            req: The request.

        Returns:
            The response, with the raw content blocks as dicts (thinking signatures kept).
        """
        message = await self._client.messages.create(**build_message_params(req))
        return ModelResponse(
            stop_reason=message.stop_reason or "",
            content=[block.model_dump(exclude_none=True) for block in message.content],
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )


def client_from_settings(settings: BedrockSettings) -> BedrockModelClient:
    """A client for the preflighted settings; the SDK reads the rest of the AWS chain itself."""
    return BedrockModelClient(settings.region, aws_profile=settings.profile)
