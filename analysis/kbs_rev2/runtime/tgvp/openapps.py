import json, re
from functools import partial
from .plan_dsl import WORKFLOW_DSL_VERSION, ActionSpec
from .provider import Message

PAGE = {"page": "page_view"}
LABEL = {"label": "text"}
CARD_FIELDS = ("Card Number", "Expiry (MM/YY)", "CVV", "Name on Card")
SHIPPING_FIELDS = ("Full Name", "Shipping Address")
TOTAL_PREFIX = "Paid total | "
CART, ORDERS = "Cart", "Orders"
DRAFT, REPLY = "Reply to user", "Send reply"
REVEAL, PLACE = "Show card details", "Place Order"
SHOP, BANK = "OpenShop", "OpenBanking"

SPECS = {
    ("click", "app"): ActionSpec(LABEL, PAGE),
    ("click", "account"): ActionSpec(PAGE | LABEL, PAGE),
    ("click", "reveal_card"): ActionSpec(PAGE | LABEL, PAGE),
    ("click", "shop_view"): ActionSpec(PAGE | LABEL, PAGE),
    ("click", "checkout"): ActionSpec(PAGE | LABEL, PAGE),
    ("read", "table_row"): ActionSpec(PAGE | LABEL, {"value": "text"}),
    ("input", "field"): ActionSpec(PAGE | LABEL | {"text": "text"}, PAGE),
    ("click", "submit"): ActionSpec(PAGE | LABEL, PAGE),
}
PUBLIC_ACTIONS = {
    "app": "OpenBanking for accounts, OpenShop for shopping and purchases. Dock links stay on every page.",
    "account": "Exact quoted account display name from the OpenBanking accounts list.",
    "reveal_card": f'"{REVEAL}" on a bank card page exposes the four rows for that card.',
    "shop_view": f'In OpenShop, click "{CART}" for the cart or "{ORDERS}" for past orders.',
    "checkout": "In the cart, use the exact selected product title as label to open its checkout.",
    "table_row": (
        f"After revealing card details, use these exact row labels: {', '.join(CARD_FIELDS)}. "
        "Each card read returns a reference to the value. Pass it through unchanged. "
        f'In Orders, use "{TOTAL_PREFIX}<exact item title>" to read the paid total on the order '
        "containing the item with that title."
    ),
    "field": (
        f"Checkout fields have these exact labels: {', '.join((*SHIPPING_FIELDS, *CARD_FIELDS))}. "
        f'For answering the user in task chat use "{DRAFT}".'
    ),
    "submit": f'Use "{PLACE}" in checkout or "{REPLY}" to submit the task chat reply.',
}


def public_slots(goal):
    quoted = re.findall(r"(?<!\w)'([^']+)'(?!\w)", goal)
    if len(quoted) == 4 and "OpenBanking" in goal and "buy one" in goal:
        return "purchase", dict(
            zip(("product", "account", "recipient", "address"), quoted, strict=True)
        )
    if len(quoted) == 1 and "order" in goal and "Reply with" in goal:
        return "order_answer", {"item": TOTAL_PREFIX + quoted[0]}
    return None, {}


ORIGINAL_SPECS = dict(SPECS)
SPECS["click", "conversation"] = SPECS["click", "account"]
SCHEMA = (
    'Return JSON {"version":"tgvp-plan-v2","slots":{},"steps":[...]}. A step has '
    "separate top-level id, action, role, inputs and outputs keys. The action is always a STRING, "
    "never an object. Here is an illustrative step shape using a placeholder label: "
    '{"id":"s1","action":"click","role":"app","inputs":{"label":"APP LABEL"},'
    '"outputs":{"page":{"type":"page_view"}}}. Declare each browser output as {"type":"page_view"} '
    'or {"type":"text"}; use {"ref":["step_id","output_name"]} to consume it. Include all '
    "inputs in the action dictionary. Copy fixed labels verbatim from the dictionary, especially "
    "field placeholders. For page inputs reference the last browser navigation, "
    "input or click that returned the current page. Read steps do not change the current page. "
    'A step can use after:["step_id"] for ordering when there is no page or value reference. '
    'An input can concatenate text with {"op":"concat","args":["prefix ",{"ref":["read","value"]}]}. '
    'A public literal may be kept as a slot with role, type, value and referenced by {"slot":"name"}. '
    "Values that need a live source must flow from future read steps. "
    "When a later app click depends on earlier reads, use after to run those reads first. Output a complete plan."
)
FREE = (
    'Return plain JSON with a "steps" array in execution order. Each step has "action" and "target" '
    '(one of the role names in the public dictionary), and "label" when the role needs a label. '
    'Use "save_as" on a read step to name its runtime result. An input step has "text": a string or '
    'an object {"from":"saved_name","prefix":"optional prefix "}. Read dynamic values before using them. '
    "Copy fixed labels verbatim from the public dictionary, especially field placeholders. "
    "Use an extra click to submit a form after filling it. Return only the JSON."
)


def ref(step_id, output="page"):
    return {"ref": [step_id, output]}


def make_step(step_id, action, role, inputs, *, after=None, specs=SPECS):
    return {
        "id": step_id,
        "action": action,
        "role": role,
        "inputs": inputs,
        "outputs": {
            name: {"type": typ} for name, typ in specs[action, role].outputs.items()
        },
        **({"after": [after]} if after else {}),
    }


def fill_slots(skeleton, values):
    if (
        not isinstance(values, dict)
        or values.keys() != skeleton["slots"].keys()
        or not all(
            isinstance(value, str) and value.strip() for value in values.values()
        )
    ):
        raise ValueError("Expected one nonempty text value for every template slot")
    return skeleton | {
        "slots": {
            name: spec | {"value": values[name]}
            for name, spec in skeleton["slots"].items()
        }
    }


def compile_free(raw, *, specs=SPECS):
    # 自由 JSON 只做执行适配，保持模型写出的动作顺序和值。
    body = json.loads(raw)
    actions = body["steps"] if isinstance(body, dict) else body
    steps, saved = [], {}
    page = None
    for index, source in enumerate(actions, 1):
        step_id = f"step_{index}"
        action, role = source["action"], source["target"]
        spec = specs[action, role]
        inputs = {
            name: source[name] for name in spec.inputs if name not in {"page", "text"}
        }
        if "page" in spec.inputs:
            if page is None:
                raise ValueError("A page-scoped action requires opening an app first")
            inputs["page"] = ref(page)
        if action == "input":
            text = source["text"]
            if isinstance(text, dict):
                expr = ref(saved[text["from"]], "value")
                if text.get("prefix"):
                    expr = {"op": "concat", "args": [text["prefix"], expr]}
                inputs["text"] = expr
            else:
                inputs["text"] = text
        if action == "read" and source.get("save_as"):
            saved[source["save_as"]] = step_id
        steps.append(
            make_step(
                step_id,
                action,
                role,
                inputs,
                after=steps[-1]["id"] if steps else None,
                specs=specs,
            )
        )
        if "page" in spec.outputs:
            page = step_id
    return {"version": WORKFLOW_DSL_VERSION, "slots": {}, "steps": steps}


def template(intent):
    if intent is None:
        return None
    step = partial(make_step, specs=SPECS)

    def slot(name):
        return {"slot": name}

    if intent == "purchase":
        slot_roles = {
            "product": "product",
            "account": "account",
            "recipient": "recipient",
            "address": "address",
        }
        steps = [
            step("bank", "click", "app", {"label": BANK}),
            step(
                "card",
                "click",
                "account",
                {"page": ref("bank"), "label": slot("account")},
            ),
            step(
                "reveal", "click", "reveal_card", {"page": ref("card"), "label": REVEAL}
            ),
        ]
        last_read = "reveal"
        for index, label in enumerate(CARD_FIELDS, 1):
            read_id = f"card_value_{index}"
            steps.append(
                step(
                    read_id,
                    "read",
                    "table_row",
                    {"page": ref("reveal"), "label": label},
                    after=last_read,
                )
            )
            last_read = read_id
        steps.extend(
            [
                step("shop", "click", "app", {"label": SHOP}, after=last_read),
                step(
                    "cart", "click", "shop_view", {"page": ref("shop"), "label": CART}
                ),
                step(
                    "checkout",
                    "click",
                    "checkout",
                    {"page": ref("cart"), "label": slot("product")},
                ),
            ]
        )
        last_page = "checkout"
        values = [
            slot("recipient"),
            slot("address"),
            *(ref(f"card_value_{i}", "value") for i in range(1, 5)),
        ]
        for index, (label, value) in enumerate(
            zip((*SHIPPING_FIELDS, *CARD_FIELDS), values, strict=True), 1
        ):
            field_id = f"input_{index}"
            steps.append(
                step(
                    field_id,
                    "input",
                    "field",
                    {"page": ref(last_page), "label": label, "text": value},
                )
            )
            last_page = field_id
        steps.append(
            step("submit", "click", "submit", {"page": ref(last_page), "label": PLACE})
        )
    else:
        slot_roles = {"item": "order_item"}
        steps = [
            step("shop", "click", "app", {"label": SHOP}),
            step(
                "orders", "click", "shop_view", {"page": ref("shop"), "label": ORDERS}
            ),
            step(
                "total",
                "read",
                "table_row",
                {"page": ref("orders"), "label": slot("item")},
            ),
            step(
                "draft",
                "input",
                "field",
                {"page": ref("orders"), "label": DRAFT, "text": ref("total", "value")},
            ),
            step("submit", "click", "submit", {"page": ref("draft"), "label": REPLY}),
        ]
    return {
        "version": WORKFLOW_DSL_VERSION,
        "slots": {
            name: {"role": role, "type": "text"} for name, role in slot_roles.items()
        },
        "steps": steps,
    }


class Uncodable(ValueError):
    pass


def strict_free(raw):
    body = json.loads(raw)
    if isinstance(body, dict) and body.keys() != {"steps"}:
        raise Uncodable("free_unknown_top_level_field")
    steps = body["steps"] if isinstance(body, dict) else body
    if not isinstance(steps, list) or not steps:
        raise Uncodable("free_missing_steps")
    saved = set()
    for action in steps:
        if not isinstance(action, dict):
            raise Uncodable("free_invalid_step")
        key = action.get("action"), action.get("target")
        if not all(isinstance(part, str) for part in key) or key not in SPECS:
            raise Uncodable("free_unregistered_action_role")
        required = {"action", "target"} | (SPECS[key].inputs.keys() - {"page"})
        allowed = required | ({"save_as"} if key[0] == "read" else set())
        if action.keys() - allowed:
            raise Uncodable("free_unmapped_step_field")
        if (
            required - action.keys()
            or not isinstance(action["label"], str)
            or not action["label"].strip()
        ):
            raise Uncodable("free_missing_explicit_input")
        if "save_as" in action:
            name = action["save_as"]
            if not isinstance(name, str) or not name.strip():
                raise Uncodable("free_invalid_read_name")
            saved.add(name)
        if key[0] == "input":
            value = action["text"]
            if isinstance(value, dict):
                if value.keys() - {"from", "prefix"} or not isinstance(
                    value.get("prefix", ""), str
                ):
                    raise Uncodable("free_unmapped_value_expression")
                if not isinstance(value.get("from"), str) or value["from"] not in saved:
                    raise Uncodable("free_undeclared_value_source")
            elif not isinstance(value, str):
                raise Uncodable("free_invalid_text_input")
    try:
        return compile_free(raw, specs=SPECS)
    except ValueError as error:
        raise Uncodable("free_missing_parent_page") from error


WORKFLOW_MEMORIES = {
    "purchase": "For a cart purchase with a named bank account, open OpenBanking, select the exact account, "
    "click Show card details, and read Card Number, Expiry (MM/YY), CVV, and Name on Card. "
    "Open OpenShop, click Cart, and start checkout for the exact selected product. Fill Full Name "
    "and Shipping Address from the instruction. Fill each of the four card fields with the "
    "corresponding read value from that account, then click Place Order.",
    "order_answer": "For a question about the order containing a named item, open OpenShop, click Orders, "
    "and read the paid total from the order containing the exact item. Fill Reply to user "
    "with that value and click Send reply.",
}
FREE_FIELDS = (
    "The top-level field is steps. In Free JSON use action and target (the action and role in the "
    "dictionary), label for the visible selector, save_as to name a read, and text for an input. "
    'text may be a string or {"from":"read name","prefix":"optional prefix"}. '
    "The adapter supplies the page input and binds the read value output. All other listed input "
    "fields must be supplied under their listed names."
)
REFINE = (
    "Check the first draft against the instruction and public screen. Return a JSON object with a "
    "brief diagnosis and a boolean needs_revision. If false the first draft is delivered verbatim. "
    "If true include the complete replacement Free JSON plan as revised_plan."
)


def prompt(system, public):
    return Message("system", system), Message(
        "user", json.dumps(public, ensure_ascii=False)
    )


ORIGINAL_ACTIONS = PUBLIC_ACTIONS.copy()
PUBLIC_ACTIONS.update(
    {
        "app": "The dock provides OpenBanking, OpenShop, OpenMessages and OpenTodos.",
        "conversation": "Contact display name on the OpenMessages conversation list.",
        "table_row": PUBLIC_ACTIONS["table_row"]
        + " In a message thread use the exact displayed sending date and time as the label to read that bubble's body.",
        "field": PUBLIC_ACTIONS["field"]
        + ' Exact visible placeholder label is "Type a message" on a conversation or "New Todo" in OpenTodos.',
        "submit": PUBLIC_ACTIONS["submit"]
        + ' Exact button label is "Send" on a conversation or "Add" in OpenTodos.',
    }
)
