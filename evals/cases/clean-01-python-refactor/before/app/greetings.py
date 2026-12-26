def greet(user):
    if user.nickname:
        return "Hello, " + user.nickname.strip() + "!"
    return "Hello, " + user.first_name.strip() + "!"
