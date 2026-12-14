# Prompts, bindings and validation

This guide reproduces the instruction strings with placeholders for public data. Braced JSON shows message bodies. Each heading identifies the role or method. All prompt fields come from the user, public observations, the action catalog, or the agent’s own previous responses and diagnostics. Reference traces, private scores and expected answers are evaluation inputs only. There was no API-enforced JSON schema.

## Frozen workflows

The files in `templates/` use two-space JSON indentation. Counts include the outer braces. For n requested labels the checkbox loop creates n slots and n checks, then adds one submit step. No paragraph task occurs on the evaluated panels.

| File stem | Steps | Slots | Lines | Binding |
|---|---:|---:|---:|---|
| checkbox-select-and-submit | n+1 | n | 43 | Exact unique labels, then submit after all checks |
| paragraph-word-and-submit | 3 | 1 | 47 | One-based word index within the visible paragraph |
| adjust-spinner-and-submit | 4 | 1 | 180 | Target integer, read and loop before submitting |
| purchase | 17 | 4 | 383 | Product, account, recipient and address |
| order_answer | 5 | 1 | 108 | Paid-total label of the quoted item |

MiniWoB uses the versioned library, an intent filter, local semantic scores, bindability and structural coverage. The archived configuration uses gamma 0.1 and a 0.70 gate. OpenApps uses public instruction patterns. Message transfer lacks a matching template. A successful programmatic hit produces the filled draft without a generation message.

## MiniWoB++ messages

Use a single user JSON object with instruction, first_screen and actions. The screen is the content returned by `catalog_screen`. The action arrays below are selected by task. On the extension, Free JSON, Workflow Memory and ReAct expose action, role and inputs only. Earlier Free JSON used the whole public list. Search comparisons exclude methods affected by the public page-field mismatch.

### Sestina fallback system

~~~~text
Return one JSON object with version "tgvp-plan-v2", slots (an object), and steps (an array). Use the public instruction, first screen and action table. Slots declare role and type, and can contain value. Types include text, bool, int, positive_int, nonnegative_int, text_list and page_number_list. Steps have unique id, action and role, with named inputs and outputs from the public action table. Use after for required predecessors. Use cases with {"from":"step_id","when":true} for alternative entries. A case can enter from null or repeat from its own step with repeat:true. Use $from for the case's source. Expressions can be literals, {"slot":"name"}, {"ref":["step_id","output_name"]}, or {"op":"operator","args":[]}. An output declares type and, for computed outputs, a value expression. Browser outputs omit value. Indices start at one. Operators are count, not, contains, and, add, sub, mod, ceil_div, lt, le, gt, ge and eq. Page-view output fields are {"has_next": "bool", "page_numbers": "page_number_list", "results": "result_list", "spinner_value": "int", "tree_labels": "text_list"}. Return the plan only. Fill every declared slot with the correct value using the public input. Example for a page with a completed form and a request to submit it: {"version":"tgvp-plan-v2","slots":{},"steps":[{"id":"send","action":"click","role":"submit_button"}]}
~~~~

### Whole-plan user

~~~~text
{"instruction": <public instruction>, "first_screen": <screen content>, "actions": <task array>}
~~~~

### Template-guided comparison system and additional user

~~~~text
Return one JSON object with version "tgvp-plan-v2", slots (an object), and steps (an array). Use the public instruction, first screen and action table. Slots declare role and type, and can contain value. Types include text, bool, int, positive_int, nonnegative_int, text_list and page_number_list. Steps have unique id, action and role, with named inputs and outputs from the public action table. Use after for required predecessors. Use cases with {"from":"step_id","when":true} for alternative entries. A case can enter from null or repeat from its own step with repeat:true. Use $from for the case's source. Expressions can be literals, {"slot":"name"}, {"ref":["step_id","output_name"]}, or {"op":"operator","args":[]}. An output declares type and, for computed outputs, a value expression. Browser outputs omit value. Indices start at one. Operators are count, not, contains, and, add, sub, mod, ceil_div, lt, le, gt, ge and eq. Page-view output fields are {"has_next": "bool", "page_numbers": "page_number_list", "results": "result_list", "spinner_value": "int", "tree_labels": "text_list"}. Return the plan only. Fill every declared slot with the correct value using the public input.
{"instruction": "Instantiate the selected JSON template as a complete executable plan. Fill its unbound slots using only the public task and first screen. Preserve its actions, objects, dependencies, conditions, branches and repeats. If it contains for_each, expand its slot and step once per item in the public target list, in list order, using distinct IDs. Resolve step_ids to the full list of generated step IDs. Emit only the executable plan, with no template directives.", "template": "<selected unfilled JSON object>"}
~~~~

### Revision after the original messages

~~~~text
assistant
<unaltered draft>
user
Return the complete corrected JSON plan using the same interface. Validator diagnostics: {"decision":"revise","issues":[{"code":<code>,"severity":<severity>,"path":<pointer>,"step_id":<id or null>}]}
~~~~

### Original Free JSON system

~~~~text
Write a complete plan using only the public instruction, first screen, and available browser actions. Return only valid JSON.
~~~~

### Extension Free JSON and Self-Refinement first system

~~~~text
Write a complete plan using only the public instruction, first screen, and available browser actions. Return only valid JSON. Each listed action has the fields action, role, and inputs.
~~~~

### Natural Language system

~~~~text
Write a complete plan using only the public instruction, first screen, and available browser actions. Return only a natural-language plan.
~~~~

### Workflow Memory system

~~~~text
Write a complete plan using only the public instruction, first screen, and available browser actions. Return only valid JSON. Each listed action has the fields action, role, and inputs.
Workflow memories:
- With one Submit button and a unique visible checkbox matching each requested label exactly, check each named checkbox. Click Submit after all requested boxes are checked.
- With one visible paragraph, one answer field and one Submit button, read the word at the requested one-based position, enter that word in the answer field, then click Submit.
- With a numeric field and two unit-step arrows, read the current value. Click up if below the requested number or down if above it. Check the value after each click. Click Submit when the value equals the requested number.
~~~~

### Self-Refinement second system and user

~~~~text
Check the first-draft Free JSON plan against the task instruction and public first screen before execution. Return a JSON object with a brief text diagnosis and a boolean needs_revision. If the plan is correct, set needs_revision to false and omit revised_plan. If it needs correction, set needs_revision to true and include the complete replacement Free JSON plan as the JSON value of revised_plan.
{"instruction":<public instruction>,"first_screen":<screen content>,"first_draft":<raw string>}
~~~~

### ReAct system and per-turn user

~~~~text
Act on the current public observation. Return one JSON object per turn.
Action format: {"thought":"<immediate intent>","action":{"action":"<listed action>","role":"<listed role>","inputs":{}}}
Finish format: {"thought":"<reason to stop>","action":{"action":"finish"}}
Use the listed action and role together. Fill inputs with the required literal values. The current page is bound automatically: omit inputs of type page_view. Indexes and page numbers are one-based. Each listed action has the fields action, role, and inputs.
Before submitting or finishing, check the current observation to confirm that all requested conditions are met.
{"instruction":<public instruction>,"observation":<current content>,"actions":<public actions>,"history":<last four entries>}
~~~~

ReAct keeps scalar observations and collection sizes in history. It allows 30 steps and two invalid-action retries per turn. The full current observation remains visible. There is no whole-plan entropy for either stepwise agent.
### MiniWoB public dictionaries

~~~~text
{
  "click-checkboxes-large": [
    {
      "action": "check",
      "role": "target_checkbox",
      "inputs": {
        "label": "text"
      },
      "outputs": {}
    },
    {
      "action": "click",
      "role": "submit_button",
      "inputs": {},
      "outputs": {}
    }
  ],
  "click-checkboxes-soft": [
    {
      "action": "check",
      "role": "target_checkbox",
      "inputs": {
        "label": "text"
      },
      "outputs": {}
    },
    {
      "action": "click",
      "role": "submit_button",
      "inputs": {},
      "outputs": {}
    }
  ],
  "use-spinner": [
    {
      "action": "read",
      "role": "spinner",
      "inputs": {},
      "outputs": {
        "page": "page_view"
      }
    },
    {
      "action": "click",
      "role": "spinner_up",
      "inputs": {},
      "outputs": {
        "page": "page_view"
      }
    },
    {
      "action": "click",
      "role": "spinner_down",
      "inputs": {},
      "outputs": {
        "page": "page_view"
      }
    },
    {
      "action": "click",
      "role": "submit_button",
      "inputs": {},
      "outputs": {}
    }
  ],
  "search-engine": [
    {
      "action": "input",
      "role": "search_box",
      "inputs": {
        "text": "text"
      },
      "outputs": {}
    },
    {
      "action": "click",
      "role": "search_button",
      "inputs": {},
      "outputs": {
        "page": "page_view",
        "passed": "nonnegative_int"
      }
    },
    {
      "action": "click",
      "role": "page_number",
      "inputs": {
        "page": "page_view",
        "number": "positive_int"
      },
      "outputs": {
        "page": "page_view"
      }
    },
    {
      "action": "click",
      "role": "next_page",
      "inputs": {
        "page": "page_view"
      },
      "outputs": {
        "page": "page_view",
        "passed": "nonnegative_int"
      }
    },
    {
      "action": "click",
      "role": "result_link",
      "inputs": {
        "page": "page_view",
        "index": "positive_int"
      },
      "outputs": {}
    }
  ],
  "read-table-2": [
    {
      "action": "read",
      "role": "table_row",
      "inputs": {
        "label": "text"
      },
      "outputs": {
        "value": "text"
      }
    },
    {
      "action": "input",
      "role": "table_answer_field",
      "inputs": {
        "label": "text",
        "text": "text"
      },
      "outputs": {}
    },
    {
      "action": "click",
      "role": "submit_button",
      "inputs": {},
      "outputs": {}
    }
  ]
}
~~~~

## OpenApps messages

Use the whole-plan user fields above with the public path and controls in first_screen. The original dictionary omits conversation and uses the original meanings. The extension includes the conversation port. The original Sestina hits never made revision requests. The original protocol allowed an additional user message containing public evidence after compact revision feedback. Extension fallback sends compact diagnostics only.
### Sestina fallback or no-template system

~~~~text
Return JSON {"version":"tgvp-plan-v2","slots":{},"steps":[...]}. A step has separate top-level id, action, role, inputs and outputs keys. The action is always a STRING, never an object. Here is an illustrative step shape using a placeholder label: {"id":"s1","action":"click","role":"app","inputs":{"label":"APP LABEL"},"outputs":{"page":{"type":"page_view"}}}. Declare each browser output as {"type":"page_view"} or {"type":"text"}; use {"ref":["step_id","output_name"]} to consume it. Include all inputs in the action dictionary. Copy fixed labels verbatim from the dictionary, especially field placeholders. For page inputs reference the last browser navigation, input or click that returned the current page. Read steps do not change the current page. A step can use after:["step_id"] for ordering when there is no page or value reference. An input can concatenate text with {"op":"concat","args":["prefix ",{"ref":["read","value"]}]}. A public literal may be kept as a slot with role, type, value and referenced by {"slot":"name"}. Values that need a live source must flow from future read steps. When a later app click depends on earlier reads, use after to run those reads first. Output a complete plan.
~~~~

### Original optional evidence user

~~~~text
Public validation details: [{"path":<pointer>,"evidence":<public evidence>}]
~~~~

### Original slot-only comparison system

~~~~text
Return only a JSON object mapping the provided unfilled slot names to text values from the instruction. Use exact labels, including any public action label prefixes. The given workflow will execute as written.
~~~~

### Slot comparison payload addition and revision user

~~~~text
"unfilled_template": <selected skeleton>
Revise only the JSON slot mapping for this same skeleton. Previous mapping: <raw slots>
Public validation details: <invalid_slots or issue array>
~~~~

### Original Free JSON system

~~~~text
Return plain JSON with a "steps" array in execution order. Each step has "action" and "target" (one of the role names in the public dictionary), and "label" when the role needs a label. Use "save_as" on a read step to name its runtime result. An input step has "text": a string or an object {"from":"saved_name","prefix":"optional prefix "}. Read dynamic values before using them. Copy fixed labels verbatim from the public dictionary, especially field placeholders. Use an extra click to submit a form after filling it. Return only the JSON.
~~~~

### Extension Free JSON and Self-Refinement first system

~~~~text
Return plain JSON with a "steps" array in execution order. Each step has "action" and "target" (one of the role names in the public dictionary), and "label" when the role needs a label. Use "save_as" on a read step to name its runtime result. An input step has "text": a string or an object {"from":"saved_name","prefix":"optional prefix "}. Read dynamic values before using them. Copy fixed labels verbatim from the public dictionary, especially field placeholders. Use an extra click to submit a form after filling it. Return only the JSON.
The top-level field is steps. In Free JSON use action and target (the action and role in the dictionary), label for the visible selector, save_as to name a read, and text for an input. text may be a string or {"from":"read name","prefix":"optional prefix"}. The adapter supplies the page input and binds the read value output. All other listed input fields must be supplied under their listed names.
~~~~

### Workflow Memory system

~~~~text
Return plain JSON with a "steps" array in execution order. Each step has "action" and "target" (one of the role names in the public dictionary), and "label" when the role needs a label. Use "save_as" on a read step to name its runtime result. An input step has "text": a string or an object {"from":"saved_name","prefix":"optional prefix "}. Read dynamic values before using them. Copy fixed labels verbatim from the public dictionary, especially field placeholders. Use an extra click to submit a form after filling it. Return only the JSON.
The top-level field is steps. In Free JSON use action and target (the action and role in the dictionary), label for the visible selector, save_as to name a read, and text for an input. text may be a string or {"from":"read name","prefix":"optional prefix"}. The adapter supplies the page input and binds the read value output. All other listed input fields must be supplied under their listed names.
Workflow memories:
- For a cart purchase with a named bank account, open OpenBanking, select the exact account, click Show card details, and read Card Number, Expiry (MM/YY), CVV, and Name on Card. Open OpenShop, click Cart, and start checkout for the exact selected product. Fill Full Name and Shipping Address from the instruction. Fill each of the four card fields with the corresponding read value from that account, then click Place Order.
- For a question about the order containing a named item, open OpenShop, click Orders, and read the paid total from the order containing the exact item. Fill Reply to user with that value and click Send reply.
~~~~

### Self-Refinement second system

~~~~text
Check the first draft against the instruction and public screen. Return a JSON object with a brief diagnosis and a boolean needs_revision. If false the first draft is delivered verbatim. If true include the complete replacement Free JSON plan as revised_plan.
The top-level field is steps. In Free JSON use action and target (the action and role in the dictionary), label for the visible selector, save_as to name a read, and text for an input. text may be a string or {"from":"read name","prefix":"optional prefix"}. The adapter supplies the page input and binds the read value output. All other listed input fields must be supplied under their listed names.
~~~~

The second user object adds first_draft as a raw string to the original public input.
### Original public dictionary

~~~~text
[
  {
    "action": "click",
    "role": "app",
    "inputs": {
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "OpenBanking for accounts, OpenShop for shopping and purchases. Dock links stay on every page."
  },
  {
    "action": "click",
    "role": "account",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Exact quoted account display name from the OpenBanking accounts list."
  },
  {
    "action": "click",
    "role": "reveal_card",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "\"Show card details\" on a bank card page exposes the four rows for that card."
  },
  {
    "action": "click",
    "role": "shop_view",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "In OpenShop, click \"Cart\" for the cart or \"Orders\" for past orders."
  },
  {
    "action": "click",
    "role": "checkout",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "In the cart, use the exact selected product title as label to open its checkout."
  },
  {
    "action": "read",
    "role": "table_row",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "value": "text"
    },
    "meaning": "After revealing card details, use these exact row labels: Card Number, Expiry (MM/YY), CVV, Name on Card. Each card read returns a reference to the value. Pass it through unchanged. In Orders, use \"Paid total | <exact item title>\" to read the paid total on the order containing the item with that title."
  },
  {
    "action": "input",
    "role": "field",
    "inputs": {
      "page": "page_view",
      "label": "text",
      "text": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Checkout fields have these exact labels: Full Name, Shipping Address, Card Number, Expiry (MM/YY), CVV, Name on Card. For answering the user in task chat use \"Reply to user\"."
  },
  {
    "action": "click",
    "role": "submit",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Use \"Place Order\" in checkout or \"Send reply\" to submit the task chat reply."
  }
]
~~~~

### Extension public dictionary

~~~~text
[
  {
    "action": "click",
    "role": "app",
    "inputs": {
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "The dock provides OpenBanking, OpenShop, OpenMessages and OpenTodos."
  },
  {
    "action": "click",
    "role": "account",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Exact quoted account display name from the OpenBanking accounts list."
  },
  {
    "action": "click",
    "role": "reveal_card",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "\"Show card details\" on a bank card page exposes the four rows for that card."
  },
  {
    "action": "click",
    "role": "shop_view",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "In OpenShop, click \"Cart\" for the cart or \"Orders\" for past orders."
  },
  {
    "action": "click",
    "role": "checkout",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "In the cart, use the exact selected product title as label to open its checkout."
  },
  {
    "action": "read",
    "role": "table_row",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "value": "text"
    },
    "meaning": "After revealing card details, use these exact row labels: Card Number, Expiry (MM/YY), CVV, Name on Card. Each card read returns a reference to the value. Pass it through unchanged. In Orders, use \"Paid total | <exact item title>\" to read the paid total on the order containing the item with that title. In a message thread use the exact displayed sending date and time as the label to read that bubble's body."
  },
  {
    "action": "input",
    "role": "field",
    "inputs": {
      "page": "page_view",
      "label": "text",
      "text": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Checkout fields have these exact labels: Full Name, Shipping Address, Card Number, Expiry (MM/YY), CVV, Name on Card. For answering the user in task chat use \"Reply to user\". Exact visible placeholder label is \"Type a message\" on a conversation or \"New Todo\" in OpenTodos."
  },
  {
    "action": "click",
    "role": "submit",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Use \"Place Order\" in checkout or \"Send reply\" to submit the task chat reply. Exact button label is \"Send\" on a conversation or \"Add\" in OpenTodos."
  },
  {
    "action": "click",
    "role": "conversation",
    "inputs": {
      "page": "page_view",
      "label": "text"
    },
    "outputs": {
      "page": "page_view"
    },
    "meaning": "Contact display name on the OpenMessages conversation list."
  }
]
~~~~

### SkillWeaver text adapter system

~~~~text
You interact with websites via Playwright scripting, written in Python. You reason step-by-step before returning code to execute your goal. You are very careful to follow the accessibility tree roles and names exactly, as incorrect roles will lead to timeout errors.
~~~~

### SkillWeaver text adapter user

~~~~text
You generate Playwright code to interact with websites.
 - If you want to click a generic button (e.g. that belongs to an element), use the full `.get_by_role()` path to
   the element (e.g. .get_by_role("group", name="Test Item").get_by_role("button", name="Go")
   instead of .get_by_role("button", name="Go"), as this is ambiguous)
 - Write exceptionally *correct* Python code.
 - You love to take advantage of functions in the knowledge_base whenever possible. You use them via Python function calls.
   It is required to use the knowledge base function corresponding to an action if it exists.
 - Use relative `goto` when you can.

Your task is $instruction.

You are currently on a webpage titled 'OpenApps', with the url '$path'.

Consider the following Accessibility Tree.
The accessibility tree is formatted like this:
[role] ["name"] [properties] {{
    [child1]
}};
[role] ["name"] [properties]; // no children

Here is an example:
<example>

article "Willy Wonka's Chocolate Factory Opens Its Gates" {{
    link "Share";
}};

article "Hogwarts Begins Accepting Applicants for Class of 2029" {{
    link "Share";
}};

... to select the first link, you can do (because name = case-insensitive substring match unless exact=True is supplied):

```python3
first_link = page.get_by_role("article", name="Willy Wonka").get_by_role("link", name="Share")
```
</example>

Here is another example:
<example>
article {{
    header "How can I install CUDA on Ubuntu 22?";
    link "Share";
}};

article {{
    header "How do I install Docker?";
    link "Share";
}};


... to select the first link, you can do:

```python3
page.get_by_role("article").filter(has=page.get_by_role("header", "How can I install CUDA")).get_by_role("link", name="Share")
```

Here, the .filter() is necessary to ensure that we select the correct `article`. This is especially important in cases where the parent
element doesn't include relevant criteria for identifying a child element.
</example>


Tips about this tree:
 - If you see a node as a child of an `iframe`, you must use `page.frame(name=...)`, and *then* access the node (via `.get_by_role` or similar).
 - Some elements will require interaction via `.select_option()`. They will be labeled as such.
   This is because they are HTML `<select>` elements, and thus cannot be interacted with via clicks.

You also have this library of Python functions available to you. Think carefully about whether you think these can be used in your code. If you conclude that you can use a function, then simply call it. These functions are all available as global variables.
<functions>
async def read_card_details(page, account: str) -> dict[str, str]:
    """Open the exact named bank account, reveal and read all four card value references."""
    raise NotImplementedError

async def checkout_cart_item(page, product: str, recipient: str, address: str,
                             number: str, expiry: str, cvv: str, holder: str) -> None:
    """Open checkout for the exact selected cart title. Pass the four read references in field order."""
    raise NotImplementedError

async def read_paid_total(page, item_title: str) -> str:
    """Read the paid order total for an exact item title in the shop's order history."""
    raise NotImplementedError

async def reply_to_user(page, text: str) -> None:
    """Write and submit a reply in the task chat."""
    raise NotImplementedError

async def create_todo(page, title: str) -> None:
    """Add a new todo with the given title."""
    raise NotImplementedError

async def read_message(page, contact: str, visible_time: str) -> str:
    """Read the body of the message with this exact displayed timestamp in the named conversation."""
    raise NotImplementedError
</functions>

Please think step by step and determine if further action needs to be taken. Because you are on the first step, please use your existing knowledge of the website to create an overall plan for how to achieve the task.
Use Playwright and complete the following Python function declaration:

async def act(page):
    ...

If further action needs to be taken, provide a code snippet to interact with the page. 
Please be noted that if you call an API that returns information retrieved from the website, you must return the result as-is, without any processing, filtering, or transformation. Do not attempt to interpret the data, extract values, or apply conditions. 
Please return the API response results or print it out exactly as received. 


If you have no more actions to perform, leave the `python_code` field blank and set the `terminate_with_result` field of your response to a non-empty string. Make sure that your terminate_with_result value is a direct response to the original task query.

Your previous actions are:
<previous_actions>
$history
</previous_actions>

Here is the current website state:
<webpage_accessibility_tree>
$state
</webpage_accessibility_tree>

Your previous actions have already executed. So your act() function should only represent NEW actions you want to take from here.
IMPORTANT: DO NOT CHANGE LANGUAGE SETTINGS! Keep everything in English, even if you are in exploration mode.

Additionally if you click a link that you expect will take you away from the current page, make that the last action in act(). Don't
write selectors that follow page navigations because you can't predict what they will be.
Make sure to continue from the current state of the UI - not necessarily the initial state. For example, if a dropdown is open, you do not need to open it again, and things like that. If it appears that the website is in a loading state, you may call `await asyncio.sleep(5)` to wait for the page to load.
Make sure you are aware of whether you have already completed the task or not.

The task is guaranteed to be possible to complete in an exact sense. Additionally, during each step, explicitly reason about the utility of each of the Python functions defined in the knowledge base with respect to the task at hand. When you are done, provide your final answer as a single result: for example, if asked for a number, simply return the number alone. If asked for the name of something, return only the name, and no additional text. Don't add any extra text to `terminate_with_result` beyond your answer. Do not overcomplicate the task; do what it asks for, and nothing more.

Do not interact with the Advanced Reporting tab if you are using Magento Admin.

For this text-only pilot use only registered callable skills in async def act(page). Use return await skill_name(page, 'literal', ...) or assign and print that result in the same round. Use await skill_name(page, 'literal', ...) for writes; multiple sequential writes are allowed. Do not emit direct Playwright calls. Read results are visible in prior outputs. Return only a JSON object with string keys step_by_step_reasoning, python_code, terminate_with_result.
~~~~

The SkillWeaver adapter follows upstream revision f2a63d65d0f6ff46ac30e817cede8797f8f25b97. The original panel supplies the first four callables only. On later rounds remove the first-step planning sentence and insert the serialized prior reasoning, code and observed output or exception in history. The adapter allows five action rounds. The empty-code correction appends two newlines, “The previous attempt produced no executable code.”, a newline and the observed error. The dispatcher interprets a restricted syntax and accepts only registered handlers. No upstream browser engine is bundled.

## Validation decisions

1. L1 rejects malformed JSON, duplicate fields, nonfinite numbers, missing schema members and incompatible versions. OpenApps also has a wire-format gate before candidate latching. Fence removal is a separate offline intervention.
2. L2 checks registered action and role pairs, declared slots, required inputs, extra transfers and output declarations. Browser outputs omit expressions. Computed outputs require them.
3. L3 checks types, expression and guard compatibility, producer references, control reachability and explicit repeat labels on self-loops.
4. L4 checks source identity with the declarations below. The count of source-to-sink rules excludes ordinary type checks and target existence.
5. L5 checks resolvability of static targets and required steps, including whether submit could bypass a required selection. Use the evidence to distinguish submission order at L5 from unreachable dependencies at L3. Future dynamic targets can still fail at execution.

An error after parsing normally requests revision. Sestina permits one model revision on fallback. A second revise decision exhausts the budget. A rejection stops the run. An accepted plan may have warnings. Validation checks admission, and task success needs independent execution evidence.

## Layer 4 rule inventory

The following seven source declarations use one parameterized MiniWoB row rule and six OpenApps field bindings. The literal check is an additional MiniWoB value predicate. Selector and completeness checks are listed separately so that the engineering counts can be reproduced.

1. MiniWoB read-table-2 checks a table_answer_field text reference to table_row.value. With known labels, unequal producer and destination labels cause wrong_source even when values happen to match. For a literal, resolve the same-label visible row and raise task_mismatch on unequal text. Missing or ambiguous rows are target errors. Checkboxes, spinner, paragraph and search have no table-source declaration. Large checkbox labels must be among requested targets. Soft checkbox semantics remain with the native judge.
2. Purchase Card Number must come from Card Number.
3. Purchase Expiry (MM/YY) must come from Expiry (MM/YY).
4. Purchase CVV must come from CVV.
5. Purchase Name on Card must come from Name on Card.
6. Order inquiry writes Paid total | <quoted item> to Reply to user. The source record must be the Orders shop view.
7. Message transfer writes the body read at the requested visible time to New Todo. The read must descend from the conversation selected by the exact contact label.

Purchase reads descend from Show card details in the selected account. Account and checkout product selectors must match the instruction. Full Name and Shipping Address are public slots. The original OpenApps validator requires a direct table_row.value reference and direct page parents. The extended validator follows each page-producing path, guards against cycles, checks the value port and type and accepts identity concatenation with an empty string. Every possible supplying edge must qualify. Literals, nonidentity transformations, missing or unrelated reads and wrong records fail provenance. Missing required destination fields or selector mismatches produce task_mismatch. An unrecognized extended instruction requests revision. The extended source pass runs after common validation accepts the plan, so a missing source diagnostic does not prove correct provenance.

The implementation is in port_validation.py, original_validation.py, kbs_openapps_intent.py and kbs_openapps_validation.py. The assessment function in delivery_assessment.py receives terminal evidence only on the evaluation side.
