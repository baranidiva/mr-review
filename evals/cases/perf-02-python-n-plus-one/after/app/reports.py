from app.db import session
from app.models import Customer, Order


def orders_with_customers(limit=500):
    orders = session.query(Order).order_by(Order.created_at.desc()).limit(limit).all()
    rows = []
    for order in orders:
        customer = session.query(Customer).filter(Customer.id == order.customer_id).one()
        rows.append({"order": order.id, "customer": customer.name, "total": order.total})
    return rows
