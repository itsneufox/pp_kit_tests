"""The tests of the player client."""


def players(server):
    john = server.join("John")
    assert john.id == 0
    assert john.wait("message")["text"] == "welcome John npc=0"
    # open.mp changes % to #.
    assert john.ask('/héal 50%s "x"  ') == ['command [/héal 50#s "x"  ] 16'], john.events[-2:]
    assert john.events[-1]["colour"] == 0x11223344

    john.command("/dialog")
    dialog = john.wait("dialog")
    assert (dialog["id"], dialog["title"], dialog["button1"], dialog["button2"]) == (7, 'Title "q"', "Yes", "No")
    assert dialog["body"] == "".join(chr(97 + i % 26) for i in range(2999))
    john.respond(dialog, text="some text")
    assert john.wait("message")["text"] == "dialog 7 1 -1 [some text]"

    john.spawn()
    john.wait("message", contains="spawned")

    others = [server.join(f"Player{i}") for i in range(20)]
    assert len({other.id for other in others}) == 20

    # All at the same time: nobody may send the text of somebody else.
    for round in range(50):
        for other in others:
            other.command(f"/{other.name} {round}")
    for other in others:
        for round in range(50):
            text = f"/{other.name} {round}"
            assert other.wait("message", contains="command")["text"] == f"command [{text}] {len(text)}"

    others[0].chat("hello")
    assert "hello" in john.wait("chat")["text"]
    others[1].command("/kick")
    others[1].wait("closed")
    others[2].quit()
    others[3].drop()

    john.command("/gmx")
    john.wait("message", timeout=20, contains="welcome John")


def tests(run):
    run("players", "echo", players=players, max_players=70)
