"""The names of the board tools, apart from the tools themselves (``api/board_tools.py``) so that a setting rule can check a name
without loading the services (ADR-079).

It lives in ``agents`` (the agent tool node is the domain that consumes the names), not in ``api``: the API depends on the domain,
never the reverse (``tests/test_import_structure.py``)."""

from __future__ import annotations

#: The tools that only read. The node offers them always.
READ_TOOLS = (
    "list_pipelines",
    "list_lanes",
    "list_states",
    "get_sort_rules",
    "list_labels",
    "list_artifact_fields",
    "list_artifacts",
    "count_artifacts",
    "search_artifacts",
    "get_artifact",
    "get_artifacts",
    "get_processing_status",
    "get_processing_results",
    "list_comments",
    "list_open_questions",
    "list_activity",
    "list_executions",
    "list_all_executions",
    "list_uncontrolled_executions",
    "get_execution",
    "get_execution_flow",
    "get_execution_position",
    "list_workbench",
    "get_workbench_file",
    "get_graph_neighbours",
    "search_docs",
    "read_doc",
)
#: The tools that change something: the node holds them back while *Allow writes* is off.
WRITE_TOOLS = (
    "create_artifact",
    "update_artifact",
    "start_processing",
    "dry_run_graph",
    "rerun_execution",
    "acknowledge_executions",
    "stop_processing",
    "add_comment",
    "archive_artifact",
    "unarchive_artifact",
    "move_artifacts",
    "archive_artifacts",
    "set_parent",
    "set_fields",
    "add_comments",
    "ask_yes_no",
)
BOARD_TOOLS = READ_TOOLS + WRITE_TOOLS
#: The tools only an agent inside a run has (ADR-111): the MCP server of the application does not offer them, there is no run to end.
RUN_ONLY_TOOLS = ("ask_yes_no",)
#: The tools that start or stop work (ADR-125 addendum, card #261): the assistant channel offers none of them (card #271 gives it one
#: safe start tool); the channels ``mcp`` and ``run`` keep them.
ASSISTANT_EXCLUDED_TOOLS = (
    "start_processing",
    "stop_processing",
    "rerun_execution",
    "acknowledge_executions",
)
