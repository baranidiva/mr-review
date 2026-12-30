"""Sample code for the README demo. It contains deliberate bugs; don't copy it."""


class UserService:
    def __init__(self, db):
        self.db = db

    def get_user(self, username):
        query = "SELECT * FROM users WHERE name = '" + username + "'"
        return self.db.execute(query).fetchone()

    def get_email_domain(self, username):
        user = self.get_user(username)
        return user.email.split("@")[1]
