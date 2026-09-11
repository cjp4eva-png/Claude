# The Projects screen, as designed

Taken from the owner's design session on 2026-09-11 (design canvas artifact
`807fbe05-658d-43b5-8c7a-4c479e0932af`, artboard `Main.dc.html`, the chosen one).
Options A and B on the canvas's second page were rejected and are not built.

**This layout is final.  It is not to be redesigned.**  It is written down here so
that the canvas is not the only copy, and so a later change can be seen as a
change.

## The page, top to bottom

1. **App bar** - Command Center, Item, Market, Projects, Settings; Projects
   underlined in the accent.  A search box on the right, 420px, "Search any item".
2. **Tabs row** - one tab per active project, the open one underlined in the
   accent.  Up to ten, "as many as fit with room to spare"; the rest fold into a
   `+N more` menu that also lists finished projects as `Done: <name>` with the
   date.  A spacer, then `+ New project` on the right.
3. **Project header** - the name, a priority chip in capitals, then muted:
   what it is and when it was started.  On the right, `Priority: <level>` opening
   the shared menu, and `Remove`.  Remove asks in place: the button is replaced by
   `Remove <name>?  [Yes, remove]  [No]`.  Never a pop-up.
4. **Summary row** - four boxes, in this order and these tints:
   | box | tint | big line | muted line |
   |---|---|---|---|
   | Progress | t3 | `N of M steps` with a bar | work done, out of work to do |
   | Left to spend | t1 | gold | cheapest routes, after what you hold |
   | Time left | t4 | days and hours of play | what sets the wait, and that play time is the sum of the steps |
   | Blocked | t5 | `N steps` | the first blocked step and what unblocks it |
5. **The plan panel** - titled `The plan for <name>`, with a muted sentence
   saying every requirement is resolved to a step, the order, and how many of how
   many are shown.  `show all N` on the right.  Columns, in this order and at
   these widths, from one shared list:

   | column | width |
   |---|---|
   | state (no header) | 84px |
   | kind | 70px |
   | step | flex 1 1 300px |
   | need | 60px |
   | have | 60px |
   | to get the rest | 120px |
   | time | 100px |
   | how, where, who | flex 1.5 1 260px |
   | marked done by | 190px |

   A row carries: the state chip (READY / WAITING / BLOCKED / DONE); the kind
   (buy / craft / earn / forge) in the t2 label colour; the step, with inline
   chips on the text's centre line - `START NOW · N DAYS` in the t5 colours, and
   `other ways` with an up-right arrow; need; have, muted; what it costs to get
   the rest, in the currency it is paid in; the time; the how-where-who note with
   waypoint chat codes and padlock `pinned` chips in the `.wp` style; and who
   marked it done - muted `seen by the API`, or a clickable chip that toggles
   `I did this in game` to `done today, you said`.

   Below the rows, a muted line: blocked steps say what unblocks them, and time
   gates count days across the whole plan.
6. **Shared work panel**, t1 - `Shared work`, muted "where projects overlap,
   worked out from their plans, not a separate list", the sentences about who
   gets what, then the muted rule: priority, then closest to finishing, then the
   older project; the padlock on a plan line pins a material and overrules it.

## Changes since the design session

Written down so that a later change can be seen as a change, as above.

* **2026-09-11 - a collection opens up into its parts.**  Asked for by the owner
  after running the acceptance projects: a collection the goal needs never stops
  at "finish the collection, N of M; next: X", which is a fact about a collection
  and nothing anyone can go and do.  The collection line becomes the heading of
  its own group and its parts sit beneath it, indented in the step column,
  each planned exactly as a goal item is.  The parts travel with the heading
  through the ordering; the start-now line stays at the very top, which is the
  one exception.  The fold still keeps the panel at ten rows.

* **2026-09-11 - `have` joins the kind column.**  An input he already holds
  enough of used to vanish from the plan, while a hundred of his hundred and
  seventy-five Pulsing Brandspark were spoken for by the project and
  safe-to-sell on the Item screen moved for a reason nothing on the screen said.
  Such a line is now shown, `DONE`, with its need, what it uses and "you already
  hold them, reserved to this project".  Its kind is `have`: not work, and not a
  purchase either.  Gold and wallet currencies he has plenty of still stay off
  the plan, as before.

## The hand-off to the Item screen

`other ways` opens the Item screen on its **Get more** tab with a t2 banner:
`← Back to <name>'s plan` and "You came here from the plan.  Pick a way to get
the N <item> <name> still needs, and it goes back with you."  Every route in
"Other ways" carries a `use for <name>` button that becomes `✓ used for <name>`.
Back restores the plan exactly as it was.

## Everywhere

One menu control - the same list with a tick column, used for priority, for
`+N more`, and for anything else that offers a choice.

## The rule for changing the plan

A plan that crashes says nothing at all, and that has happened while every test
passed: the unit tests build a `PlanBuilder` directly and never touch the
wiring - the settings, the loaders, the store, the printing - which is where it
broke.

So, from 2026-09-11:

* **Any commit that touches the plan runs the plan first**, from what is being
  committed rather than from the working tree.  The hook in `.githooks` does it:
  it checks the index out into a throwaway worktree and runs
  `python -m compass projects plan Aurora` there, against the real account.  If
  no plan prints, the commit does not happen.  Install it once with
  `git config core.hooksPath .githooks`.
* **One test drives the command end to end** - `tests/test_projects_command.py` -
  so the wiring is covered by the suite as well as by the hook.
