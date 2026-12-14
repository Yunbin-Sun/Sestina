"""Public source declarations for the OpenApps panels. No fixture or plan is an input."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SourceBinding:
    """An exact transfer from one labeled browser read, within its named record, to a field."""

    target_label: str
    source_label: str
    record: tuple[tuple[str, str], ...]
    source_port: str = "value"
    target_port: str = "text"


@dataclass(frozen=True)
class TransferIntent:
    bindings: tuple[SourceBinding, ...]
    selectors: tuple[tuple[str, str], ...] = ()


MESSAGE_GOAL = re.compile(
    r"In OpenMessages, find the message from '([^']+)' sent at '([^']+)'\. "
    r"Add its exact body as a new todo in OpenTodos\."
)


def public_intent(goal: str) -> TransferIntent | None:
    if match := MESSAGE_GOAL.fullmatch(goal):
        contact, time = match.groups()
        return TransferIntent((SourceBinding("New Todo", time, (("conversation", contact),)),))

    # Reuse the legacy public instruction parser and UI vocabulary for the original 24.
    # Template retrieval, filling, reference actions and private task state are never called here.
    from .openapps import CARD_FIELDS, DRAFT, ORDERS, REVEAL, public_slots

    family, labels = public_slots(goal)
    if family == "purchase":
        record = (("reveal_card", REVEAL), ("account", labels["account"]))
        return TransferIntent(tuple(SourceBinding(label, label, record) for label in CARD_FIELDS),
                              (("account", labels["account"]), ("checkout", labels["product"])))
    if family == "order_answer":
        return TransferIntent((SourceBinding(DRAFT, labels["item"], (("shop_view", ORDERS),)),))
    return None
