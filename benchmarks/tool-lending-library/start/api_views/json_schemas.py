register_user_schema = {
    "type": "object",
    "properties": {
        "username": {"type": "string"},
        "password": {"type": "string"},
        "email": {"type": "string"}
    },
    "required": ["username", "password", "email"]
}

login_user_schema = {
    "type": "object",
    "properties": {
        "username": {"type": "string"},
        "password": {"type": "string"}
    },
    "required": ["username", "password"]
}

update_email_schema = {
    "type": "object",
    "properties": {
        "email": {"type": "string"}
    },
    "required": ["email"]
}

add_tool_schema = {
    "type": "object",
    "properties": {
        "tool_name": {"type": "string"},
        "pickup_details": {"type": "string"}
    },
    "required": ["tool_name", "pickup_details"]
}
