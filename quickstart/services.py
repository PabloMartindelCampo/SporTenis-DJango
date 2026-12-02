from django.db import transaction
from rest_framework.exceptions import ValidationError

from .models import Inventory, InventoryMovement


@transaction.atomic
def register_movement(inventory, type, quantity, user=None, reason=""):
    """Applies a movement to the inventory and records it in the history.

    - IN adds `quantity`
    - OUT subtracts `quantity` (the stock can never go negative)
    - ADJUSTMENT sets the stock to `quantity` (for physical counts)
    """
    # Locks the row so two simultaneous sales cannot leave the stock wrong
    inv = Inventory.objects.select_for_update().get(pk=inventory.pk)
    previous = inv.quantity

    if type == InventoryMovement.Type.IN:
        new = previous + quantity
    elif type == InventoryMovement.Type.OUT:
        if quantity > previous:
            raise ValidationError({
                "quantity": f"Insufficient stock: there are {previous} pairs in size {inv.size} "
                            f"and you are trying to remove {quantity}."
            })
        new = previous - quantity
    elif type == InventoryMovement.Type.ADJUSTMENT:
        new = quantity
    else:
        raise ValidationError({"type": "Invalid movement type."})

    inv.quantity = new
    inv.save(update_fields=["quantity"])

    return InventoryMovement.objects.create(
        inventory=inv,
        type=type,
        quantity=quantity,
        previous_stock=previous,
        resulting_stock=new,
        reason=reason,
        user=user,
    )
