# Observability contract

Implemented: each connection in the Live Workflow inspector now shows its **design class** (from `closed-loop.js`), labelled "from source reading, not a run". The runtime statuses (CONSUMPTION_CONFIRMED, AVAILABLE_UNCONFIRMED, SHADOW_ONLY, ...) still come from publications and are unchanged. The four dimensions (running, connected, contributing, improving) stay independent.

Not implemented: the extended labels CONNECTED_AND_CONSUMED, AVAILABLE_NOT_REACHED, AVAILABLE_NOT_APPLIED, CONTEXT_ONLY, WAITING_FOR_QUALIFICATION, BLOCKED_BY_MISSING_EVIDENCE, BLOCKED_BY_MISSING_CAPABILITY, UNEXERCISED were not added to the derivation. The decision journey was not extended to measured future impact.
