from typing import TYPE_CHECKING

from . import inventory
from .payments import charge

if TYPE_CHECKING:
    from .reports import Summary


class Order:
    def total(self):
        import decimal
        return decimal.Decimal(0)
