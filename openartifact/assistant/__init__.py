"""The assistant of the application (card #175): one assistant per instance, defined in the settings (ADR-125).

``prompt`` holds the fixed system prompt (code, not a setting), ``config`` the setting ``assistant.config`` and its checks,
``freeze`` the definition one session keeps. The session itself (the loop, the tools) is built on top of this later.
"""
