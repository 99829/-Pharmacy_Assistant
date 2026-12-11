"""The ordering agent: LLM understands the message, tested services do the work.

The LLM never computes prices or stock. It only turns text into an
`Understanding`; every number in a reply comes from app.services.
"""
