from flask import Response

from models.user_model import *

def populate_db():
    db.drop_all()
    db.create_all()
    User.init_db_users()
    response_text = '{ "message": "Database populated." }'
    response = Response(response_text, 200, mimetype='application/json')
    return response

def basic():
    response_text = '{ "message": "Lendshed tool library API" }'
    response = Response(response_text, 200, mimetype='application/json')
    return response

def ready():
    response = Response('{ "status": "ready" }', 200, mimetype='application/json')
    return response
