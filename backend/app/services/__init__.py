"""Business rules. Pure Python, no HTTP, no AI. Used by the API, the agent and scripts.

Rule for every service function: it takes a `Session`, does its work and may
`flush()`, but it never calls `commit()`. The caller (an API endpoint, the agent,
a script) decides when the whole unit of work is committed, so several service
calls can succeed or fail together in ONE transaction.
"""
