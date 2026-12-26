def display_name(user):
    """Nickname if set, otherwise the first name."""
    return (user.nickname or user.first_name).strip()


def greet(user):
    return f"Hello, {display_name(user)}!"
