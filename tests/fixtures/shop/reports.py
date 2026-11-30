from shop.orders import Order


def build():
    from .payments.gateway import send
    return send
