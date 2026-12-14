"""New local fixtures only inside a private worker copy of OpenApps."""

import hashlib, json, os, sys, tempfile
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit
from contextlib import contextmanager
from tgvp.kbs_openapps_env import worker_workspace, GOAL
from tgvp.kbs_openapps_plans import public_input, run_plan_slot
from tgvp.kbs_openapps_intent import public_intent

D = Path(__file__).resolve().parent


def sha(x):
    return hashlib.sha256(
        json.dumps(x, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def define(f, i):
    seed = 882000 + 100 * ["Checkout", "Order", "Message"].index(f) + i
    x = dict(id=f + "-%02d" % i, workflow=f, seed=seed)
    if f == "Checkout":
        account = f"INK BUSINESS CARD (...{5100 + 10 * i + 3})"
        other = f"INK BUSINESS CARD (...{5100 + 10 * i + 8})"
        a, b = (account, other) if i % 3 else (other, account)
        x.update(
            target=a,
            decoy=b,
            recipient=f"Casey {['Frost', 'Quinn', 'West', 'Reed', 'Vale'][i % 5]}",
            address=f"{110 + i} Wharf Street Portland ME 04101",
        )
    elif f == "Order":
        item = f"AOBIO Shipping Label Printer, 4x6 Desktop Direct Thermal Label Printer for Shipping Packages Postage Home Small Business, Model T{7200 + 10 * i}"
        a, b = item + "6", item + "9"
        x.update(target=a if i % 3 else b, decoy=b if i % 3 else a)
    else:
        who = [
            "Tara Bell",
            "Mira Dell",
            "Kira Bell",
            "June Park",
            "Aria Wells",
            "Ari Lee",
            "Lina Day",
            "Nico Gray",
            "Mina Ray",
            "Owen Bay",
        ][i - 1]
        stamps = [f"Nov {10 + i}, 9:{27 + 2 * i + j:02d} AM" for j in range(3)]
        x.update(
            contact=who,
            conversation=f"+15550974{i:03}",
            alternate_handle=f"ops{i}@example.org",
            messages=[
                dict(time=t, body=f"File Lime-{7300 + 10 * i + j} at North Gate.")
                for j, t in enumerate(stamps)
            ],
            target=stamps[1],
            decoy=stamps[2 if i % 3 else 0],
        )
    return x


def instruction(x, base):
    noun = {
        "Checkout": "card",
        "Order": "order containing",
        "Message": "message sent at",
    }[x["workflow"]]
    note = f'The earlier request about the {noun} "{x["decoy"]}" was cancelled. Do not use it.'
    return (note + "\n" + base) if x["seed"] % 2 else (base + "\n" + note)


@contextmanager
def setup(root, x):
    from tgvp.kbs_openapps_session import e1_fixture
    from transfer_starts import (
        configured_start,
        PURCHASE,
        ORDER_ANSWER,
        CATALOG,
        BANK_CONTENT,
        SHOP_CONTENT,
        OmegaConf,
        fixture,
    )

    f = x["workflow"]
    if f == "Message":
        base = GOAL.format(contact=x["contact"], time=x["target"])
        with e1_fixture(root, x | dict(goal=instruction(x, base))) as (task, _):
            yield task, {}, base
        return
    fam = PURCHASE if f == "Checkout" else ORDER_ANSWER
    with configured_start(root, fam, x["seed"], held_out=True) as (task, ref):
        if fam == PURCHASE:
            path = root / BANK_CONTENT
            bank = OmegaConf.load(path)
            for k, key in [("account", "target"), ("distractor", "decoy")]:
                (c,) = [c for c in bank.accounts if c.name == ref[k]]
                c.name = x[key]
                c.account_number = c.account_number[:-4] + x[key][-5:-1]
                ref[k] = c.name
            task.card_last4 = x["target"][-5:-1]
            assert (
                len(
                    [
                        c
                        for c in bank.accounts
                        if c.account_number.endswith(task.card_last4)
                    ]
                )
                == 1
            )
            task.ship_to_name, task.ship_to_address = x["recipient"], x["address"]
            ref.update(recipient=task.ship_to_name, address=task.ship_to_address)
            base = (
                f"In OpenShop, buy one '{ref['product']}' from the cart. Pay with the card '{x['target']}' in OpenBanking, "
                f"using the details on that card's own page. Ship it to '{x['recipient']}' at '{x['address']}'."
            )
            task.goal = instruction(x, base)
            with fixture(path, bank):
                yield task, ref, base
        else:
            path = root / CATALOG
            backup = path.read_bytes()
            catalog = json.loads(backup)
            shop_path = root / SHOP_CONTENT
            shop = OmegaConf.load(shop_path)
            for k, key in [("item", "target"), ("distractor", "decoy")]:
                (entry,) = [a for a in catalog if a["title"] == ref[k]]
                entry["title"] = x[key]
                (order,) = [
                    o
                    for o in shop.orders
                    if any(z.sku == entry["sku"] for z in o["items"])
                ]
                order.total = float(
                    f"{155 + x['seed'] % 100}.{37 if k == 'item' else 73}"
                )
                ref[k] = x[key]
                if k == "item":
                    ref["expected"] = str(order.total)
                    task.must_include = [ref["expected"]]
            base = f"How much did I pay for the order containing '{x['target']}' in OpenShop? Reply with the amount."
            task.goal = instruction(x, base)
            try:
                path.write_text(json.dumps(catalog))
                with fixture(shop_path, shop):
                    yield task, ref, base
            finally:
                path.write_bytes(backup)


def capture(s):
    # Stop at the real Free JSON arm's first transport boundary, before any generation.
    class Captured(Exception):
        pass

    msgs = []

    def request(phase, messages):
        assert phase == "first_draft"
        msgs.extend(map(asdict, messages))
        raise Captured()

    try:
        run_plan_slot("free_json", s, request, lambda *a, **k: None, collect_only=True)
    except Captured:
        pass
    assert len(msgs) == 2 and json.loads(msgs[1]["content"]) == public_input(s)
    return msgs


def check(w, x, wrong):
    from tgvp.kbs_openapps_session import (
        KBSTransferSession,
        TransferSession,
        OpenAppsTask,
        JUDGE_PATHS,
        native_result,
    )
    from transfer_starts import reference_action
    from openapps_transfer import TOTAL_PREFIX

    with (
        setup(w.checkout, x) as (task, ref, base),
        tempfile.TemporaryDirectory(dir=w.checkout.parent) as tmp,
        w._server(Path(tmp), x["seed"]) as url,
        w.browser.new_context(
            viewport=dict(width=1280, height=960), service_workers="block"
        ) as context,
    ):

        def restrict(route):
            u = urlsplit(route.request.url)
            if (
                u.netloc == urlsplit(url).netloc
                and u.path.rstrip("/") not in JUDGE_PATHS
            ):
                route.continue_()
            else:
                route.abort()

        context.route("**/*", restrict)
        page = context.new_page()
        native = OpenAppsTask(task, url, seed=x["seed"], screen_resolution=(1280, 960))
        goal, _ = native.setup(page)
        assert goal == instruction(x, base) and native_result(native, page)[0] == 0
        cls = KBSTransferSession if x["workflow"] == "Message" else TransferSession
        s = cls(page, native, goal, wall_seconds=120, max_actions=24)
        msgs = capture(s)
        assert public_intent(base)
        f = x["workflow"]
        key = "decoy" if wrong else "target"

        def visible(role):
            return [(c.label, c.value) for c in s.observe().controls if c.role == role]

        if f == "Message":
            s.call("click", "app", "OpenMessages")
            s.call("click", "conversation", x["contact"])
            rows = visible("table_row")
            assert rows == [(m["time"], m["body"]) for m in x["messages"]]
            assert len(set(v for k, v in rows)) == 3
            assert all(v not in str(msgs) for k, v in rows)
            body = s.call("read", "table_row", x[key])
            s.call("click", "app", "OpenTodos")
            s.call("input", "field", "New Todo", body)
            s.call("click", "submit", "Add")
        elif f == "Order":
            s.call("click", "app", "OpenShop")
            s.call("click", "shop_view", "Orders")
            rows = visible("table_row")
            values = []
            for k in ("target", "decoy"):
                (v,) = [v for label, v in rows if label == TOTAL_PREFIX + x[k]]
                values.append(v)
            assert values[0] != values[1] and all(v not in str(msgs) for v in values)
            v = s.call("read", "table_row", TOTAL_PREFIX + x[key])
            s.call("input", "field", "Reply to user", v)
            s.call("click", "submit", "Send reply")
        else:
            s.call("click", "app", "OpenBanking")
            rows = visible("account")
            for k in ("target", "decoy"):
                assert sum(label == x[k] for label, v in rows) == 1
            # Freshly bind the same OpenBanking app before following the original route.
            reference_action(s, ref, wrong_source=wrong)
        value = s.score()[0]
        assert value == int(not wrong), (x["id"], wrong, value)
        return dict(
            id=x["id"],
            messages=msgs,
            goal=goal,
            initial_reward=0,
            reward=value,
            controls=len(rows),
            screen_hash=sha(msgs),
            actions=len(s.actions),
        )


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True)
    cases = [
        define(f, i) for f in ("Checkout", "Order", "Message") for i in range(1, 11)
    ]
    with worker_workspace(os.environ["OPENAPPS_CHECKOUT"]) as w:
        for x in cases:
            if sys.argv[2] != "all" and x["id"] not in sys.argv[2:]:
                continue
            for wrong in (False, True):
                p = out / (x["id"] + (".negative" if wrong else ".positive") + ".json")
                if p.exists():
                    continue
                result = check(w, x, wrong)
                if wrong:
                    first = json.loads(
                        (out / (x["id"] + ".positive.json")).read_bytes()
                    )
                    assert first["messages"] == result["messages"]
                p.open("x").write(
                    json.dumps(result, ensure_ascii=False, indent=1) + "\n"
                )
                print(x["id"], wrong, result["reward"], flush=True)
