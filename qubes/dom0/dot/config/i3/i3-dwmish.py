#!/usr/bin/env python3
# i3-dwmish.py — Make i3 behave like DWM (master+stack)
# Features:
# - Per-workspace master & stack using marks ("dwm_master", "dwm_stack")
# - New windows go to stack; first window becomes master
# - Promote focused -> master (swap)
# - Adjust master width in % (20–80) with +/- 5 steps (per workspace)
# - Optional simple “monocle” via fullscreen toggle
#
# Usage:
#   i3-dwmish.py daemon     # run event loop
#   i3-dwmish.py promote    # focused -> master
#   i3-dwmish.py push       # move focused to stack
#   i3-dwmish.py inc|dec    # grow/shrink master area
#   i3-dwmish.py monocle    # toggle fullscreen of focused
#   i3-dwmish.py cycle      # focus next in stack (like dwm's j)
#   i3-dwmish.py cycleback  # focus prev in stack (like dwm's k)

import sys
import json
from pathlib import Path
import i3ipc

MASTER_MARK = "dwm_master"
STACK_MARK  = "dwm_stack"
STATE_FILE  = Path.home() / ".cache/i3-dwmish.json"

DEFAULT_RATIO = 55   # percent
STEP = 5
MIN_PCT = 20
MAX_PCT = 80

def load_state():
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text())
        except Exception:
            pass
    return {}

def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state))

def ws_key(ws):
    # key state per workspace (name is fine)
    return ws.name if ws else "__now__"

def get_ws(tree):
    focused = tree.find_focused()
    return focused.workspace() if focused else None

def con_by_mark(tree, mark):
    cons = tree.find_marked(mark)
    return cons[0] if cons else None

def ensure_layout(i3):
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    # identify master & stack
    master = con_by_mark(tree, MASTER_MARK)
    stack = con_by_mark(tree, STACK_MARK)
    # If no windows, nothing to do.
    wins = [w for w in ws.leaves() if not w.floating]
    if not wins:
        return
    if not master:
        # First window becomes master
        focused = tree.find_focused()
        if focused and focused.workspace().name == ws.name and not focused.floating:
            focused.command(f"mark --add {MASTER_MARK}")
        else:
            wins[0].command(f"mark --add {MASTER_MARK}")
        master = con_by_mark(i3.get_tree(), MASTER_MARK)

    # If no stack container yet but we have other windows, create it by splitting
    stack = con_by_mark(i3.get_tree(), STACK_MARK)
    if not stack and len(wins) > 1:
        # split workspace horizontally so master left, stack right
        master.command("split h")
        # Move all non-master windows to the sibling (which becomes stack container)
        tree = i3.get_tree()
        master = con_by_mark(tree, MASTER_MARK)
        ws = get_ws(tree)
        # sibling of master’s parent side
        parent = master.parent
        if parent and parent.layout in ("splith", "splitv"):
            # Determine right sibling for stack
            siblings = parent.nodes
            # ensure master is first (left)
            if siblings and siblings[0].id != master.id:
                master.command("move left")
            # Now create the stack container by moving a win right and marking its parent
            others = [w for w in ws.leaves() if w.id != master.id and not w.floating]
            if others:
                others[0].command("move right")
                # The sibling container is now at index 1
                parent = con_by_mark(i3.get_tree(), MASTER_MARK).parent
                if parent and len(parent.nodes) > 1:
                    right = parent.nodes[1]
                    right.command(f"mark --add {STACK_MARK}")
                    right.command("layout splitv")
    # Make sure all non-master leaves live under the stack container
    tree = i3.get_tree()
    ws = get_ws(tree)
    master = con_by_mark(tree, MASTER_MARK)
    stack = con_by_mark(tree, STACK_MARK)
    if master and stack:
        for w in ws.leaves():
            if w.id != master.id and not w.floating and w.workspace().name == ws.name:
                # if it’s not under the stack container, move it there
                anc = w
                under_stack = False
                while anc and anc.type != "workspace":
                    if anc.id == stack.id:
                        under_stack = True
                        break
                    anc = anc.parent
                if not under_stack:
                    w.command(f'[con_mark="{STACK_MARK}"] focus')
                    w.command("move window to mark " + STACK_MARK)
        # ensure stack container layout vertical like dwm stack
        stack.command("layout splitv")

def set_master_pct(i3, pct):
    pct = max(MIN_PCT, min(MAX_PCT, pct))
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    master = con_by_mark(tree, MASTER_MARK)
    stack = con_by_mark(tree, STACK_MARK)
    if not (master and stack):
        return
    # Set master container width as percentage of its parent split
    master.command(f"resize set width {pct} ppt")

    # persist per-workspace
    state = load_state()
    state[ws_key(ws)] = {"pct": pct}
    save_state(state)

def get_master_pct(i3):
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return DEFAULT_RATIO
    state = load_state()
    return state.get(ws_key(ws), {}).get("pct", DEFAULT_RATIO)

def promote(i3):
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    focused = tree.find_focused()
    master = con_by_mark(tree, MASTER_MARK)
    if not focused or not master or focused.id == master.id:
        return
    # Swap marks: focused becomes master; old master moves to stack
    focused.command(f"mark --add {MASTER_MARK}")
    master.command(f"unmark {MASTER_MARK}")
    push_to_stack(i3, con=master)
    # keep ratio
    set_master_pct(i3, get_master_pct(i3))

def push_to_stack(i3, con=None):
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    if con is None:
        con = tree.find_focused()
    ensure_layout(i3)
    stack = con_by_mark(i3.get_tree(), STACK_MARK)
    if stack and con:
        stack.command("focus")
        con.command(f"move window to mark {STACK_MARK}")
        stack.command("layout splitv")

def cycle_stack(i3, reverse=False):
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    stack = con_by_mark(tree, STACK_MARK)
    if not stack:
        return
    # gather leaves under stack
    leaves = [w for w in ws.leaves() if not w.floating and is_under(stack, w)]
    if not leaves:
        return
    focused = tree.find_focused()
    try:
        idx = [w.id for w in leaves].index(focused.id)
        nxt = leaves[(idx - 1) % len(leaves)] if reverse else leaves[(idx + 1) % len(leaves)]
    except ValueError:
        nxt = leaves[0]
    nxt.command("focus")

def is_under(ancestor, node):
    a = node
    while a and a.type != "workspace":
        if a.id == ancestor.id:
            return True
        a = a.parent
    return False

def toggle_monocle(i3):
    i3.command("fullscreen toggle")

def on_window_new(i3, e):
    # Any new tiling window -> stack, unless this is the first window
    ensure_layout(i3)
    tree = i3.get_tree()
    ws = get_ws(tree)
    if not ws:
        return
    nonfloat = [w for w in ws.leaves() if not w.floating]
    if len(nonfloat) == 1:
        # first window already becomes master in ensure_layout()
        set_master_pct(i3, get_master_pct(i3))
    else:
        push_to_stack(i3, con=e.container)

def on_window_close(i3, e):
    # Rebalance marks if master disappeared
    i3.main_quit()  # will relaunch by exec_always; simpler & robust
    # (Alternatively, you could re-elect a master here and continue.)

def daemon():
    i3 = i3ipc.Connection()
    ensure_layout(i3)
    set_master_pct(i3, get_master_pct(i3))
    i3.on("window::new", on_window_new)
    i3.on("window::close", on_window_close)
    i3.main()

def main():
    i3 = i3ipc.Connection()
    cmd = sys.argv[1] if len(sys.argv) > 1 else "daemon"
    if cmd == "daemon":
        daemon()
    elif cmd == "promote":
        promote(i3)
    elif cmd == "push":
        push_to_stack(i3)
    elif cmd == "inc":
        set_master_pct(i3, get_master_pct(i3) + STEP)
    elif cmd == "dec":
        set_master_pct(i3, get_master_pct(i3) - STEP)
    elif cmd == "monocle":
        toggle_monocle(i3)
    elif cmd == "cycle":
        cycle_stack(i3, reverse=False)
    elif cmd == "cycleback":
        cycle_stack(i3, reverse=True)
    else:
        print("Unknown command")

if __name__ == "__main__":
    main()
