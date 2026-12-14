"""Registered-call syntax only. No generated code is evaluated."""

import ast
from .provider import Message


def dispatch_skill(code, handlers):
    tree = ast.parse(code)
    calls = []
    if len(tree.body) == 1 and isinstance(
        function := tree.body[0], ast.AsyncFunctionDef
    ):
        if function.name == "act":
            names = set()
            for index, statement in enumerate(function.body):
                if isinstance(statement, ast.Expr) and isinstance(
                    statement.value, ast.Call
                ):
                    display = statement.value
                    if (
                        isinstance(display.func, ast.Name)
                        and display.func.id == "print"
                        and not display.keywords
                        and len(display.args) == 1
                        and isinstance(display.args[0], ast.Name)
                        and display.args[0].id in names
                    ):
                        calls.append((None, [display.args[0].id], None))
                        continue
                if (
                    not isinstance(statement, (ast.Return, ast.Expr, ast.Assign))
                    or not isinstance(statement.value, ast.Await)
                    or isinstance(statement, ast.Return)
                    and index != len(function.body) - 1
                    or isinstance(statement, ast.Assign)
                    and (
                        len(statement.targets) != 1
                        or not isinstance(statement.targets[0], ast.Name)
                    )
                ):
                    break
                call = statement.value.value
                if (
                    not isinstance(call, ast.Call)
                    or not isinstance(call.func, ast.Name)
                    or call.func.id not in handlers
                    or call.keywords
                    or not call.args
                    or not isinstance(call.args[0], ast.Name)
                    or call.args[0].id != "page"
                    or not all(
                        isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                        for arg in call.args[1:]
                    )
                ):
                    break
                binding = (
                    statement.targets[0].id
                    if isinstance(statement, ast.Assign)
                    else None
                )
                if binding is not None:
                    names.add(binding)
                calls.append(
                    (call.func.id, [arg.value for arg in call.args[1:]], binding)
                )
            else:
                result = None
                saved = {}
                for name, args, binding in calls:
                    result = saved[args[0]] if name is None else handlers[name](*args)
                    if binding is not None:
                        saved[binding] = result
                return result
    raise ValueError(
        "Use registered skill calls with page and literal text arguments inside async def act(page)"
    )


SYSTEM = "You interact with websites via Playwright scripting, written in Python. You reason step-by-step before returning code to execute your goal. You are very careful to follow the accessibility tree roles and names exactly, as incorrect roles will lead to timeout errors."
USER = r"""You generate Playwright code to interact with websites.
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
    @@@Open the exact named bank account, reveal and read all four card value references.@@@
    raise NotImplementedError

async def checkout_cart_item(page, product: str, recipient: str, address: str,
                             number: str, expiry: str, cvv: str, holder: str) -> None:
    @@@Open checkout for the exact selected cart title. Pass the four read references in field order.@@@
    raise NotImplementedError

async def read_paid_total(page, item_title: str) -> str:
    @@@Read the paid order total for an exact item title in the shop's order history.@@@
    raise NotImplementedError

async def reply_to_user(page, text: str) -> None:
    @@@Write and submit a reply in the task chat.@@@
    raise NotImplementedError

async def create_todo(page, title: str) -> None:
    @@@Add a new todo with the given title.@@@
    raise NotImplementedError

async def read_message(page, contact: str, visible_time: str) -> str:
    @@@Read the body of the message with this exact displayed timestamp in the named conversation.@@@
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

For this text-only pilot use only registered callable skills in async def act(page). Use return await skill_name(page, 'literal', ...) or assign and print that result in the same round. Use await skill_name(page, 'literal', ...) for writes; multiple sequential writes are allowed. Do not emit direct Playwright calls. Read results are visible in prior outputs. Return only a JSON object with string keys step_by_step_reasoning, python_code, terminate_with_result.""".replace(
    "@@@", '"""'
)


def prompt(instruction, state, path="/", history="", *, extended=True, correction=""):
    """History is the upstream serialization of executed actions and their results."""
    from string import Template

    text = USER
    if history:
        text = text.replace(
            "Because you are on the first step, please use your existing knowledge of the website to create an overall plan for how to achieve the task.",
            "",
        )
    if not extended:
        text = (
            text[: text.index("async def create_todo")].rstrip()
            + "\n"
            + text[text.index("</functions>") :]
        )
    return Message("system", SYSTEM), Message(
        "user",
        Template(text).substitute(
            instruction=instruction, state=state, path=path, history=history
        )
        + correction,
    )
