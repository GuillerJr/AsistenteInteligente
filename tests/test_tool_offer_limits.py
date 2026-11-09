"""The broader catalog preserves existing tools at Codex's wire limits."""

from jarvis_core.codex import MAX_DYNAMIC_TOOL_BYTES, MAX_DYNAMIC_TOOLS
from jarvis_core.tool_discovery import fit_model_tool_specs


def test_tool_envelope_keeps_established_tools_and_prefers_discovery_over_duplicate_metadata():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 1))
    search = {"name": "tool_search"}
    gateway_status = {"name": "gateway_status"}
    assert fit_model_tool_specs((*base, gateway_status, search)) == (*base, search)


def test_tool_envelope_limits_utf8_json_bytes_without_dropping_an_existing_mcp_tool():
    mcp = {"name": "mcp_existing", "description": "x" * (MAX_DYNAMIC_TOOL_BYTES - 100)}
    new_tool = {"name": "sessions_search", "description": "ó" * 40}
    assert fit_model_tool_specs((mcp, new_tool)) == (mcp,)


def test_tool_envelope_sheds_canvas_before_its_node_discovery_tools():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 2))
    discovery = ({"name": "nodes_status"}, {"name": "node_describe"})
    assert fit_model_tool_specs((*base, *discovery, {"name": "canvas"})) == (*base, *discovery)


def test_tool_envelope_sheds_the_recording_pair_together():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 3))
    desktop = ({"name": "desktop_observe"}, {"name": "desktop_action"})
    recording = ({"name": "desktop_sequence"}, {"name": "desktop_record_action"})
    assert fit_model_tool_specs((*base, *desktop, *recording)) == (*base, *desktop)


def test_tool_envelope_keeps_the_dashboard_read_and_write_contracts_together():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 2))
    publish = {"name": "publish_panel"}
    dashboard = ({"name": "dashboard_read"}, {"name": "dashboard"})
    assert fit_model_tool_specs((*base, *dashboard)) == (*base, *dashboard)
    assert fit_model_tool_specs((*base, publish, *dashboard)) == (*base, publish)


def test_tool_envelope_sheds_telegram_delivery_before_route_discovery():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 2))
    listing = {"name": "conversations_list"}
    delivery = ({"name": "conversations_send"}, {"name": "conversations_turn"})
    assert fit_model_tool_specs((*base, *delivery, listing)) == (*base, listing)


def test_tool_envelope_keeps_message_discovery_and_actions_together():
    base = tuple({"name": f"established_{index}"} for index in range(MAX_DYNAMIC_TOOLS - 3))
    message = tuple({"name": name} for name in ("message", "message_targets", "message_history"))
    listing = {"name": "conversations_list"}
    assert fit_model_tool_specs((*base, *message)) == (*base, *message)
    assert fit_model_tool_specs((*base, *message, listing)) == (*base, listing)


def test_oversized_mcp_schema_cannot_hide_a_required_child_output():
    mcp = {"name": "mcp_large", "description": "x" * MAX_DYNAMIC_TOOL_BYTES}
    child = {"name": "structured_output"}
    assert fit_model_tool_specs((mcp, child), ("mcp_large",)) == (child,)
