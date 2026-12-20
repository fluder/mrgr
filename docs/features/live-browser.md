# Live browser

A diff tells you what changed, not whether it works. The live browser lets you check: a real Chromium runs next to your code and streams to your screen, so you can use the app the agent just changed, from a laptop or a phone.

<!-- TODO: desktop and phone screenshots: Deploy → Browser with DevTools open -->

## How it fits your day

The agent says the signup form is fixed, and it already checked: it opened the form in a live browser, submitted it and read the network log. You open the same session from your phone, right where the agent left it, then fill in the form yourself with an edge case it missed and tell it what you saw.

## Open a browser

Go to **Deploy → Browser** and choose **New Tab** (or **+**).

- Each tab is a separate Chromium with its own screen; you can run several at once.
- It runs on the same machine as your code, so `localhost` addresses of your dev servers and deployed services just work.
- The toolbar has **Back**, **Reload**, an address bar, **DevTools**, **Display settings** and **Add to agent context**.

## Use it from any device

- **Mouse and keyboard** work as in a normal browser.
- **On a touchscreen:** tap to click, drag with one finger to scroll, pinch with two fingers to zoom the view (toggle with **Enable/Disable pinch zoom**).
- The page's mouse cursor is shown on your screen, so you can see when you're over a link.

## Display and quality

In **Display settings**:

- **Screen size:** desktop sizes (Full HD, HD+, HD, WXGA, XGA) or phone and tablet sizes (iPhone 14, iPhone SE, iPhone XR, Android M, iPad) to check your app's mobile layout.
- **Quality:** from **Ultra Low** (good for a weak mobile connection) to **Ultra**.

## DevTools

**DevTools** shows the page's **Console** and **Network** requests, and lets you run JavaScript in the page.

## Works with your agents

- **Agents check their own work.** An agent opens pages, clicks, types, scrolls, reads the page and the network log, takes screenshots, and uploads or downloads files through `mrgr browser`. You can watch it happen in the same session, and take over at any time. See [What agents can do in mrgr](agent-access.md).
- **Shared context.** **Add to agent context** gives the agent the session you're looking at, so "this button" means something.
- **Logins.** When a coding agent needs a browser login, the page opens in a live browser session automatically, so you can log in from wherever you are.

## Streaming

The video is streamed through a MediaMTX server, which mrgr.io provides. Streaming traffic is a paid add-on (not available yet).

## Limitations and roadmap

- Without a reachable streaming server, there is no picture.
- Streaming quality depends on your connection; lower the quality on mobile data.
- Copy and paste between your device and the remote browser isn't supported yet.
- File upload and download are available to agents (`mrgr browser upload`/`download`), not yet in the browser's toolbar.
- Upcoming: an Android emulator streamed the same way, for checking mobile apps.
