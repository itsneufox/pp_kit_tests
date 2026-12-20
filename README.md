# pp_kit_tests

Runs the tests of the `pp_` libraries on a real open.mp server, with real players. Works on Linux and Windows.

## Use

```bash
python3 run.py ../pp_commands
```

The first time, it downloads open.mp, the compiler and the plugins, and builds the player client. `python3 setup.py` does that again.

You need Python 3.9 and `g++`. On 64-bit Linux, the server also needs the 32-bit versions of libc, libstdc++ and libatomic.

## Write tests

A library has a `tests/tests.py`:

```python
def tests(run):
    run("commands", "commands")
    run("shared groups", "shared", filterscripts=["shared_script"])
```

This runs `tests/commands.pwn` and `tests/shared.pwn` as gamemodes. Each one gets its own server. A gamemode prints `FAIL: ...` for everything that is wrong, and this at the end:

```pawn
printf("MY_TEST_RESULT failures=%d", failures);
```

sscanf, FileManager and the MySQL plugin are there too, for the tests that ask for them:

```python
run("texts", "texts", plugins=("crashdetect", "PawnPlus", "FileManager"), components=("sscanf",))
```

Compiler warnings, run time errors and errors in the log also fail the test. The other options are explained in `run.py`, at `class Test`.

## Tests with players

```python
def heal(server):
    john = server.join("John")
    ann = server.join("Ann")
    assert john.ask("/heal Nobody") == ["That player isn't connected."]

    john.command("/ban")
    dialog = john.wait("dialog")
    john.respond(dialog, text="Ann")
    ann.wait("closed")


def tests(run):
    run("heal", "heal", players=heal)
```

| Function | What it does |
|---|---|
| `server.join(name)` | A new player, up to 64. Waits until they are in the server |
| `server.log()` | The server's log so far |
| `player.id` | The player's id |
| `player.command(text)`, `player.chat(text)` | Type something |
| `player.ask(text, seconds=0.3)` | Use a command and return the messages that came back |
| `player.wait(event, timeout=5, contains="")` | The next `message`, `chat`, `dialog`, `restart` or `closed` |
| `player.collect(seconds=0.3)` | All new events |
| `player.respond(dialog, button=1, item=-1, text="")` | Answer a dialog. Button 0 is the right one, or ESC |
| `player.spawn()` | Spawn |
| `player.ride(vehicle, seat=0)` | Be in a vehicle near the player, who has to be spawned. Seat 0 is the driver |
| `player.walk()` | Be on foot, also to leave a vehicle |
| `player.quit()`, `player.drop()` | Leave, or lose the connection |

Let players join one after the other: open.mp blocks an address when too many join at the same moment.

The client can only connect to `127.0.0.1`.

## GitHub Actions

In the library, `.github/workflows/tests.yml`:

```yaml
name: Tests

on:
  push:
    branches:
      - '**'
  pull_request:
  workflow_call:

permissions:
  contents: read

jobs:
  tests:
    uses: itsneufox/pp_kit_tests/.github/workflows/library.yml@v1.1.0
    with:
      version: v1.1.0
```

Both versions must be the same. The library keeps using that version until you change it.

Under `with:` you can also use:

| Option | What it does |
|---|---|
| `packages: mariadb-server` | Installs more Ubuntu packages |
| `windows_packages: vcredist2012` | Installs Chocolatey packages on Windows |
| `systems: '["ubuntu-latest"]'` | Only runs the tests there |

## Credits

The player client uses the network code of [RakSAMP](https://github.com/YashasSamaga/RakSAMP) by jlfm, bartekdvd and P3ti, with RakNet. It's downloaded when you build the client, and isn't part of this repository.

## License

[MIT](LICENSE), for the files in this repository.
