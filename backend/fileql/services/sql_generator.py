"""SQL generation service -- orchestrates context assembly + LLM call.

This is the core query pipeline:
1. Context assembly (local FTS5, <300ms)
2. Prompt construction (model-tier-aware)
3. LLM call (streaming if possible)
4. Response parsing
"""

import json
import re
import time
from typing import Any

from fileql.core.config import settings
from fileql.core.exceptions import LLMError, LLMNotConfiguredError
from fileql.core.logging import get_logger
from fileql.models.chat import ConversationMessage, GeneratedSQL
from fileql.services.context_assembler import AssembledContext, ContextAssembler
from fileql.services.agentic_retriever import AgenticRetriever, RetrievalResult
from fileql.services.llm_router import call_llm, detect_model_tier, should_use_file_native
from fileql.storage.metadata_store import MetadataStore


logger = get_logger("fileql.sqlgen")


_SYSTEM_PROMPT_TEMPLATE = """You are a SQL query generator. Given a database schema and a natural language question, generate the correct SQL query.

Database dialect: {dialect}

Rules:
- Generate ONLY valid {dialect} SQL
- Use the exact table and column names from the schema
- For Snowflake: prefer schema-qualified table names (<schema>.<table>)
- Use the exact values from the value profiles when filtering (respect case sensitivity)
- For JSON/JSONB columns with json_paths, use the appropriate accessor syntax (e.g. column->>'path' for Postgres, JSON_VALUE for SQL Server)
- Always include appropriate JOINs based on the foreign key relationships
- Add LIMIT {default_limit} unless the user specifically asks for all results
- Return your response as JSON with this structure:
  {{"sql": "SELECT ...", "explanation": "Brief explanation of what the query does", "tables_used": ["table1", "table2"], "confidence": 0.9}}
- If you're unsure about the query, set confidence lower
- Do NOT include any markdown formatting, just raw JSON"""

_CONTEXT_HEADER = """
Here is the relevant database schema:

```yaml
{yaml_context}
```
"""

_USER_PROMPT_TEMPLATE = """Question: {question}"""

_CONVERSATION_CONTEXT = """
Previous conversation:
{history}

Based on this context, answer the follow-up question.
"""


class SQLGenerator:
    """Generates SQL from natural language using the context assembly pipeline."""

    def __init__(self, store: MetadataStore):
        self._assembler = ContextAssembler(store)
        self._retriever = AgenticRetriever(store)

    async def generate(
        self,
        metadata_id: str,
        question: str,
        dialect: str = "postgres",
        llm_model: str = "",
        llm_api_key: str = "",
        conversation_history: list[ConversationMessage] | None = None,
    ) -> tuple[GeneratedSQL, dict[str, float]]:
        """Generate SQL for a natural language question.

        Returns (GeneratedSQL, timing_phases).
        """
        phases: dict[str, float] = {}

        if not llm_model or not llm_api_key:
            raise LLMNotConfiguredError()

        # Phase 1: Agentic Retrieval (fast path <300ms, agentic <1s)
        t0 = time.perf_counter()
        retrieval = self._retriever.retrieve(
            metadata_id=metadata_id,
            query=question,
            top_k=settings.fts_top_k_tables,
            dialect=dialect,
        )
        phases["routing_ms"] = retrieval.routing_time_ms
        phases["assembly_ms"] = retrieval.assembly_time_ms
        phases["context_tokens"] = retrieval.token_estimate
        phases["retrieval_path"] = 1.0 if retrieval.retrieval_path == "agentic" else 0.0
        phases["retrieval_iterations"] = float(retrieval.iterations)

        # Wrap into AssembledContext for compatibility
        context = AssembledContext(
            yaml_context=retrieval.yaml_context,
            tables_used=retrieval.tables_used,
            token_estimate=retrieval.token_estimate,
            routing_time_ms=retrieval.routing_time_ms,
            assembly_time_ms=retrieval.assembly_time_ms,
            search_results=retrieval.search_results,
        )

        use_file_native = should_use_file_native(llm_model)
        logger.info(
            "sqlgen.context_ready model=%s file_native=%s token_est=%s tables_used=[%s] retrieval_path=%s iterations=%s",
            llm_model,
            use_file_native,
            context.token_estimate,
            ", ".join(retrieval.tables_used),
            retrieval.retrieval_path,
            retrieval.iterations,
        )
        if not retrieval.tables_used:
            logger.warning("sqlgen.no_tables_in_context query='%s' — LLM will guess without schema", question)

        # Phase 2: Build prompts
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(
            dialect=dialect,
            default_limit=settings.default_limit,
        )

        # Model-tier-aware: for frontier models, context is focused retrieval
        # For open-source, embed everything in system prompt (paper's finding)
        if use_file_native:
            system_prompt += _CONTEXT_HEADER.format(yaml_context=context.yaml_context)
            user_prompt = _USER_PROMPT_TEMPLATE.format(question=question)
        else:
            # Open source: pack context into user prompt for better results
            user_prompt = _CONTEXT_HEADER.format(yaml_context=context.yaml_context)
            user_prompt += "\n" + _USER_PROMPT_TEMPLATE.format(question=question)

        # Add conversation history if present
        if conversation_history:
            history_text = self._format_history(conversation_history)
            user_prompt = _CONVERSATION_CONTEXT.format(history=history_text) + user_prompt

        # Phase 3: LLM Call
        t1 = time.perf_counter()
        logger.info(
            "sqlgen.llm_call model=%s sys_chars=%s user_chars=%s",
            llm_model,
            len(system_prompt),
            len(user_prompt),
        )
        llm_response = await call_llm(
            model=llm_model,
            api_key=llm_api_key,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.0,
            max_tokens=2048,
            timeout=settings.llm_timeout_seconds,
        )
        phases["llm_ms"] = round((time.perf_counter() - t1) * 1000, 2)

        content = llm_response.get("content", "") or ""
        logger.info(
            "sqlgen.llm_response model=%s content_len=%s snippet=%s",
            llm_response.get("model", llm_model),
            len(content),
            content[:200].replace("\n", " "),
        )

        if llm_response.get("usage"):
            phases["llm_prompt_tokens"] = llm_response["usage"].get("prompt_tokens", 0)
            phases["llm_completion_tokens"] = llm_response["usage"].get("completion_tokens", 0)

        # Phase 4: Parse response
        generated = self._parse_llm_response(content, dialect, context)

        return generated, phases

    def _parse_llm_response(
        self, content: str, dialect: str, context: AssembledContext
    ) -> GeneratedSQL:
        """Parse the LLM's JSON response into GeneratedSQL."""
        # Try to extract JSON from the response
        content = content.strip()

        # Remove markdown code blocks if present
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*\n?", "", content)
            content = re.sub(r"\n?```\s*$", "", content)

        try:
            data = json.loads(content)
            sql = (
                data.get("sql")
                or data.get("query")
                or data.get("sql_query")
                or data.get("statement")
                or ""
            )
            return GeneratedSQL(
                sql=sql,
                explanation=data.get("explanation", ""),
                tables_used=data.get("tables_used", context.tables_used),
                confidence=float(data.get("confidence", 0.5)),
                dialect=dialect,
            )
        except (json.JSONDecodeError, TypeError):
            # Fallback: try to extract SQL directly
            content_str = content if isinstance(content, str) else str(content)
            sql = content_str
            # Look for SQL in the content
            sql_match = re.search(r"(?:SELECT|WITH)\s+.+", content_str, re.DOTALL | re.IGNORECASE)
            if sql_match:
                sql = sql_match.group(0).strip()
                # Remove trailing non-SQL content
                sql = re.sub(r"\n\n.+$", "", sql, flags=re.DOTALL)

            return GeneratedSQL(
                sql=sql,
                explanation="",
                tables_used=context.tables_used,
                confidence=0.3,  # Lower confidence for non-JSON responses
                dialect=dialect,
            )

    def _format_history(self, history: list[ConversationMessage]) -> str:
        """Format conversation history for context."""
        parts = []
        for msg in history[-5:]:  # Last 5 messages
            if msg.role == "user":
                parts.append(f"User: {msg.question}")
            else:
                if msg.sql:
                    parts.append(f"SQL: {msg.sql}")
                if msg.result_summary:
                    parts.append(f"Result: {msg.result_summary}")
                if msg.error:
                    parts.append(f"Error: {msg.error}")
        return "\n".join(parts)
