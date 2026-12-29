"""Connect MCP tools to any pipeline engine through an explicit port.

This module owns neither a worker nor a subprocess. The execution adapter
owns scheduling, cancellation, resource limits, and result persistence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .models import JsonObject


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineRequest[Identity]:
    """Carry a tool payload across the pipeline boundary.

    Attributes:
        pipeline: Registered application pipeline identifier.
        principal: Identity already authorized by the tool registry.
        payload: Application payload, without shell interpolation.

    """

    pipeline: str
    principal: Identity
    payload: JsonObject


class PipelineExecutor[Identity](Protocol):
    """Schedule or execute a pipeline without prescribing its engine."""

    def execute(self, *, request: PipelineRequest[Identity]) -> JsonObject:
        """Execute using the adapter's lifecycle and resource policy.

        Args:
            request: Authorized pipeline invocation.

        Returns:
            Structured result or a durable job reference.

        """
        ...


class PipelineTool[Identity]:
    """Adapt any execution engine into a standard registered MCP tool."""

    def __init__(
        self,
        *,
        pipeline: str,
        executor: PipelineExecutor[Identity],
    ) -> None:
        """Bind a registered pipeline to its execution adapter.

        Args:
            pipeline: Fixed pipeline identifier, not client-selected code.
            executor: Engine owning execution and cleanup.

        """
        self._pipeline: str = pipeline
        self._executor: PipelineExecutor[Identity] = executor

    def __call__(
        self,
        *,
        principal: Identity,
        arguments: JsonObject,
    ) -> JsonObject:
        """Forward an authorized tool call to the pipeline adapter.

        Args:
            principal: Identity checked by the registry.
            arguments: Application-owned pipeline payload.

        Returns:
            Execution result or job reference.

        """
        return self._executor.execute(
            request=PipelineRequest(
                pipeline=self._pipeline,
                principal=principal,
                payload=arguments,
            ),
        )
