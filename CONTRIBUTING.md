# Contributing

t3os is small on purpose, and I want it to stay that way.

- **Bug reports are the best help.** Use the issue form. Say which PC you have.
- **Fixes are welcome** when they are small and you hit the bug yourself. Say how
  you found it, what you changed, and what you saw when you tested it.
- **Ask first about anything new**, in [Discussions](https://github.com/pingdotgg/t3os/discussions).
  I will close most feature PRs. You are free to fork.

## Check your change

```sh
python3 -m unittest discover tests
git ls-files '*.sh' | xargs shellcheck --severity=warning
```

A change to what the installer or first boot does needs the full install test,
`tests/vm-install.sh`. It needs a Linux machine with KVM, 12 GB of free RAM and 30 GB
of disk, and takes about 20 minutes. If you cannot run it, say so in the PR.

A change to `stick/layer.sh` or to the package lists also needs the test with a layer:

```sh
stick/layer.sh
T3OS_LAYER=$PWD/stick/.cache/t3os-packages.squashfs tests/vm-install.sh
```

The Release workflow builds the layer in the same way, tests it, and publishes that file.

`main` can be broken. People install the [newest release](https://github.com/pingdotgg/t3os/releases/latest).
