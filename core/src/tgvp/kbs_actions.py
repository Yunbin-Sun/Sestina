"""Public action directory shared by the M-A Free JSON and ReAct planners."""

ACTION_FIELDS = "Each listed action has the fields action, role, and inputs."


def public_actions(ports):
    return [{key: port[key] for key in ("action", "role", "inputs")} for port in ports]
