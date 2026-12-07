# Locked requirements

`ci.txt` is the hash-locked install set used by CI and `make install`: the runtime
dependency (PyYAML), the `dev` extra from `pyproject.toml` and every transitive
dependency, each pinned to one version with its sha256 hashes. It is resolved
"universally" (one file with environment markers), so the same file is valid on
Linux for Python 3.11 and 3.12. It does not include the optional `anthropic` extra,
so nothing installed from it can call a paid API.

## Regenerate

Run from the repository root with [uv](https://docs.astral.sh/uv/) (any recent
version; it was generated with uv 0.11.32):

```sh
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --generate-hashes -o requirements/ci.txt
```

To move every pin to the newest allowed version, add `--upgrade`; to move one
package, add `--upgrade-package <name>`. Without either flag, uv keeps the existing
pins where they still satisfy `pyproject.toml`.

If you do not have uv, install it into a separate tools environment rather than
the project one:

```sh
python3 -m venv ~/.venvs/tools && ~/.venvs/tools/bin/pip install uv
~/.venvs/tools/bin/uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --generate-hashes -o requirements/ci.txt
```

## Check before committing a new lock

```sh
python3.12 -m venv /tmp/lockcheck && /tmp/lockcheck/bin/python -m pip install --require-hashes -r requirements/ci.txt
/tmp/lockcheck/bin/pip-audit -r requirements/ci.txt --require-hashes --disable-pip
rm -rf /tmp/lockcheck
```

Repeat the install with `python3.11` if a pin changed that has markers for older
Pythons.
