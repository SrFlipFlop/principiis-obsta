import jsonschema

from api_views.users import token_validator, error_message_helper
from config import db
from api_views.json_schemas import *
from flask import jsonify, Response, request, json
from models.user_model import User
from models.tool_model import Tool


def get_all_tools():
    return_value = jsonify({'Tools': Tool.get_all_tools()})
    return return_value


def add_new_tool():
    request_data = request.get_json()
    try:
        jsonschema.validate(request_data, add_tool_schema)
    except:
        return Response(error_message_helper("Please provide a proper JSON body."), 400, mimetype="application/json")
    resp = token_validator(request.headers.get('Authorization'))
    if "error" in resp:
        return Response(error_message_helper(resp), 401, mimetype="application/json")
    else:
        user = User.query.filter_by(username=resp['sub']).first()

        # check if user already has this tool name
        tool = Tool.query.filter_by(user=user, tool_name=request_data.get('tool_name')).first()
        if tool:
            return Response(error_message_helper("Tool Already exists!"), 400, mimetype="application/json")
        else:
            newTool = Tool(tool_name=request_data.get('tool_name'), pickup_details=request_data.get('pickup_details'),
                           user_id=user.id)
            db.session.add(newTool)
            db.session.commit()
            responseObject = {
                'status': 'success',
                'message': 'Tool has been added.'
            }
            return Response(json.dumps(responseObject), 200, mimetype="application/json")


def get_by_name(tool_name):
    resp = token_validator(request.headers.get('Authorization'))
    if "error" in resp:
        return Response(error_message_helper(resp), 401, mimetype="application/json")
    else:
        tool = Tool.query.filter_by(tool_name=str(tool_name)).first()
        if tool:
            responseObject = {
                'tool_name': tool.tool_name,
                'pickup_details': tool.pickup_details,
                'owner': tool.user.username
            }
            return Response(json.dumps(responseObject), 200, mimetype="application/json")
        else:
            return Response(error_message_helper("Tool not found!"), 404, mimetype="application/json")
