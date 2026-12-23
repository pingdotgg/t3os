# Changelog

The setup prompt always gets the newest release. An agent updates an installed PC from
these notes, with [UPDATING.md](UPDATING.md).

**How to write an entry.** "On a box you already have" has one item for each change that
an installed box needs, or the word "Nothing". The agent reads the diff too, so say what
the diff does not: why, when to skip it, what it closes, and how to see that it worked.

```text
**short-name: what changes, in a few words**
- Why: what goes wrong without it
- Do: the steps, or "install the changed files"
- Only when: what must be true on the box. Leave this out if it is for every box
- Restarts: what closes or restarts, or "nothing"
- Check: a command and what it must show
```

"New installs only" lists changes that an installed box cannot get, such as the disk
layout.

## v0.0.2

Apps on an agent's screen run at full speed when nobody watches.

### On a box you already have

**screen-speed: apps no longer crawl or freeze on a screen that nobody watches**
- Why: with no VNC viewer, Xvnc shows one frame a second. An app that draws with OpenGL
  and waits for each frame then looks frozen, and WebGL pages are slow
- Do: install `/usr/local/bin/t3os-space` and run `systemctl --user restart t3os-spaced`.
  The daemon then keeps a silent viewer on each screen
- Restarts: `t3os-spaced`, which closes every agent's screen and its apps. Wait until
  `t3os-space list` is empty, or write it under `pending`
- Check: with no viewer, `DISPLAY=:99 timeout 7 glxgears` shows about 60 FPS, not 1. If
  somebody started an app with `vblank_mode=0` because of this, that is not needed any more

### New installs only

Nothing.

## v0.0.1

Alpha Release 0.0.1, the first public release.

### On a box you already have

Nothing.

### New installs only

**The firewall.** An update leaves it off, because it could close a port that somebody uses
from the internet. The doctor then warns about `sandbox.firewall`, and that is expected.
Tell the user that `t3os guide firewall` says how to turn it on.
