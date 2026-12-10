# Web-chat response controller

Issue #72 adds the direct host-integration composition point between the landed lifecycle adapter and provider-adherence controller. It is intentionally small: no new contract, schema, receipt family, retrieval path, lifecycle operation, prompt-selection mechanism, or deployment behavior is introduced.

## Response path

`reference.web_chat_response_controller.WebChatResponseController` performs one `memory.begin_turn` through the existing `WebChatMemoryAdapter`, prepares an ephemeral provider payload containing the original request identity and adapter-returned memory context, then calls the injected provider.

When the caller declares `RequiredFact` descriptors, the response is evaluated by the existing deterministic provider-adherence logic. A partial or absent answer may receive at most one bounded safe-label repair instruction. The host receives an answer only when the final adherence outcome is `complete`. Malformed answers, leakage-sensitive answers, provider failures, missing required memory, and still-incomplete repaired answers fail closed.

When no required recovered facts are declared, `no_context` and `unavailable` memory states are deliberately non-blocking. The provider is called once and a string answer may be returned. Other unusable memory states still fail closed.

## Privacy and identity

`execute_provider_adherence_with_answer` returns `ProviderAdherenceExecution`. Its final checked answer exists only as an ephemeral field marked `repr=False`; the nested `ProviderAdherenceReceipt` remains the durable/loggable surface and contains only request identity, counts, outcomes, opaque fact IDs, leakage-marker IDs, and terminal category.

The compatibility function `execute_provider_adherence` still returns only the privacy-safe receipt, so existing callers do not acquire raw provider content accidentally.

The response controller injects or verifies the original request ID for every provider call. The optional repair call is derived from a deep copy of the same payload, so request identity cannot drift. Caller-owned request and provider payload objects are never mutated. The adapter-owned `memory_context` field is reserved and cannot be overridden by a caller payload.

Raw prompts and provider responses are not persisted by this controller or its receipt. Exception text from an injected provider is normalized to a bounded failure category rather than propagated into loggable error representations.

## Scope boundary

Tests use fakes only. This work performs no provider, browser, gateway, database, deployment, or live runtime execution. It does not modify storage, retrieval, ranking, migration, lifecycle semantics, or prompt selection.

The controller is a reference integration tested with fake providers. Production provider behavior and operational readiness require separate validation.
