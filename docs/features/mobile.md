# On your phone

When an agent writes the code, most of your work is reading it, trying it and deciding what happens next. None of that needs a desk. mrgr's phone layout is a first-class way of working, not a shrunken desktop.

<!-- TODO: phone screenshots: home screen icon, Agent pane, Review, streamed browser -->

## How it fits your day

You ask the agent for a change from the laptop and leave. A push notification tells you it has handed its work in. On your phone you go down its list of changes in Review, reject one with a reason, land the other two, fix a line in the editor, check the result in the live browser and push. Then you switch to another project and do the same there.

## Install it as an app

mrgr is a Progressive Web App. There is no app store and nothing to pair with a desktop.

- **iPhone / iPad (Safari):** Share → **Add to Home Screen**.
- **Android (Chrome):** menu → **Install app** (or **Add to Home screen**).
- **Desktop (Chrome, Edge):** the install icon in the address bar.

It then opens full screen, without browser bars. App updates arrive automatically with each new mrgr version.

## Notifications

In **Settings → Notifications**, choose **Enable on this device** (and **Send test** to check). You can pick **What to notify about**: **Agent finished**, **Agent failed** and **Changes ready for review**, and mute single projects. [Team](teams.md) members writing to you and token budget alerts also arrive as notifications. On iPhone, notifications work once mrgr is added to the home screen.

## The phone layout

On screens up to 768 px wide:

- **Code**, **Review** and **Deploy** sit side by side; swipe left and right to move between them.
- The **Agent** pane opens full screen. Swipe to switch between agent sessions.
- In **Code**, the explorer and the editor fold into an accordion (vertical in portrait, horizontal in landscape).
- Theme settings are kept separately for phone and desktop, so you can use a different look on each.

## Typing code on a touchscreen

In the editor, text fields and terminals, mrgr replaces the phone's native keyboard with its own:

- a letters layer and a numbers/symbols layer, with key repeat when you hold a key;
- in the editor it starts collapsed, so it doesn't cover the code you're reading; the Back button collapses it, then closes it;
- in terminals, a toolbar adds **^C**, **^D**, **^Z**, **Tab**, **↑** and **↓**.

The editor also supports touch scrolling with inertia, pinch to zoom, a magnifier, tap to place the cursor and dragging the scrollbar.

## Limitations and roadmap

- The on-screen keyboard has no arrow keys, Esc, Ctrl/Alt or bracket keys yet (terminals get arrows and Ctrl shortcuts through their toolbar).
- No offline mode: the app shell is cached, but everything else needs a connection to your agent.
