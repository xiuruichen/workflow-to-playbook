# Trying playbook for a week: a guide for engineers

This page is for an engineer who agrees to try playbook and tell someone how it went. Installing and connecting take a few minutes. How long `/playbook:learn` takes depends on how many past sessions you have; it has not been timed on your own month of sessions. On the 84 sessions of one engineer's public logs (about three weeks, 319 typed messages) it took about 2.5 minutes, 85 turns, with Claude Sonnet; `playbook connect` read them in 22 seconds. playbook itself sends nothing anywhere. `/playbook:learn` and the `consult` tool show Claude your earlier typed messages through your own Claude Code, as any message you type is sent; leave out projects you do not want read. What this guide asks you to send is only counts.

playbook is a preview. Its own tests say it covers about one in three of the instructions an engineer gives again in a later session, and most of what people paste into several sessions. It works with Claude Code only.

## Day 1: set up

1. Install it, as the [Claude Code tool page](claude-code-tool.md#install-about-2-minutes) says.
2. Run `playbook connect`. It lists your projects and asks before it reads anything. Leave out any project you do not want read, there or with `--exclude NAME`.
3. Restart Claude Code. In Claude Code, type `/playbook:learn`. Claude reads your earlier remarks and proposes rules. This uses your normal Claude Code allowance.
4. Run `playbook review` in a terminal. Read each proposal. Approve what you would want Claude to follow from now on, edit what is nearly right, reject the rest. Rejecting is useful: it is how the tool learns what is not a rule for you.

## During the week

Work as usual. New sessions are read in the background, and new proposals wait for you. When Claude is about to do something one of your approved rules says to ask about, it stops and shows you the rule. Let the action through or stop it, whichever is right at that moment.

Once or twice during the week, run `playbook review` again for the new proposals.

## At the end: what to send

Run:

```
playbook totals
```

(`totals` is new in v0.3.0b5; use v0.3.0b8 or newer: it counts the sessions since you connected, and v0.3.0b6 fixed a bug that turned playbook off in projects with their own `playbook` package. If `playbook --version` shows an older version, install the newest release as the README says.) It prints only counts: sessions started since you connected, sessions with remarks or decisions, proposals approved, edited and rejected, rules in force, and how often a pause was answered and how. It prints no rule text, none of your words, and no project or file names. Send that output, and if you like, answers to these three questions:

1. Which approved rule, if any, saved you from repeating yourself? (You may describe it in general words, or not at all.)
2. How many pauses were wrong: they stopped something you would never want to be asked about? (A number; 0 is a fine answer.)
3. Would you keep it switched on?

## Removing it

`playbook disconnect` removes the plugin from Claude Code. `playbook data --delete` deletes everything playbook stored (it asks first). Then uninstall the package as you installed it.
