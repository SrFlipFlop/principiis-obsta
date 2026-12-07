from config import db
from sqlalchemy.orm import relationship
from sqlalchemy import ForeignKey


class Tool(db.Model):
    __tablename__ = 'tools'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    tool_name = db.Column(db.String(128), unique=True, nullable=False)
    pickup_details = db.Column(db.String(128), nullable=False)

    user_id = db.Column(db.Integer, ForeignKey('users.id'))
    user = relationship("User", back_populates="tools")

    def __init__(self, tool_name, pickup_details, user_id=user_id):
        self.tool_name = tool_name
        self.pickup_details = pickup_details
        self.user_id = user_id

    def __repr__(self):
        return f"<User(tool_name={self.tool_name}, user={self.user})>"

    def json(self):
        return {'tool_name': self.tool_name, 'user': self.user.username}

    @staticmethod
    def get_all_tools():
        return [Tool.json(user) for user in Tool.query.all()]
