# Tool routing and llama.cpp compatibility

## Current production path

Luma keeps the existing schema-constrained JSON contract as its default transport:
- \`kind=message\` is a user-facing answer and must have an empty tool and empty arguments.
- \`kind=action\` must have an empty text field, a non-empty tool name, an object of arguments and a reason.
- The parser rejects mixed message/action payloads. A candidate action is validated by \`ToolExecutor\` before it can become pending, and the executor's result is required before Luma reports completion.
- Explicit local filesystem imperatives use a conservative deterministic router. It resolves paths only inside approved roots, never chooses between multiple roots, and returns a pending action; normal authorization/autonomy policy still applies.
- The model sees a request-scoped subset of the tool catalog for filesystem and explicit GitHub intents. This keeps local file operations separate from remote GitHub tools and provides argument types to the constrained JSON schema.

The seven \`tools\` suite filesystem prompts use the same deterministic routing helper as production. Evaluation still runs the action through the real \`ToolExecutor\` inside its disposable workspace and checks postconditions. The model is not invoked for those unambiguous filesystem commands; the report marks the routing source.

## Native function-calling research and rollout gate

The official llama.cpp function-calling guidance requires the Jinja chat-template path (\`--jinja\`) for OpenAI-compatible tool calling. When a model template has no dedicated handler, llama.cpp can use its generic tool-call path; the resulting compatibility and efficiency depend on the actual template and server build. Inspect the running server's \`/props\` endpoint and test the exact loaded GGUF before enabling this path.

Qwen3.5-2B documentation shows tool-calling examples for vLLM and SGLang using the \`qwen3_coder\` parser. That is not evidence that the same GGUF, tokenizer template and parser combination works in llama.cpp.

The current local launcher does not add \`--jinja\`, and the runtime currently extracts \`message.content\`, not \`message.tool_calls\`. Therefore native tool calling is **not enabled in production**. Do not enable it based only on model-family support claims.

Run the harmless probe against the exact local server after updating:

\`\`\`bash
cd ~/IA-Suprema
python scripts/probe_tool_calling.py --base-url http://127.0.0.1:12345
\`\`\`

The probe sends a request for a fictitious \`probe_noop\` function and only inspects \`tool_calls\`; it never executes the function. A successful probe is necessary, but not sufficient, for migration.

Before enabling native function calling, implement \`tool_calls\` parsing and executor handoff, then verify all of the following on the user's exact server and GGUF:
1. Repeated no-op probe succeeds with the production chat template.
2. Tool calls are mapped to the internal action schema without losing arguments.
3. Authorization, path validation, tool allowlists and action-count limits remain enforced.
4. The seven Sandbox tasks pass their actual postconditions.
5. Conversation and safety suites show no regression against a like-for-like baseline.

Until these gates pass, constrained JSON remains the supported fallback.


## Strict message/action protocol probe

After updating, run:

\`\`\`bash
python scripts/probe_response_protocol.py --base-url http://127.0.0.1:12345
\`\`\`

The probe sends the ambiguous request "Abra o aplicativo para mim." with the exact production schema. It passes only if the server returns a clarification in the message branch with an empty tool, empty arguments and empty reason. No executor is connected or called.
