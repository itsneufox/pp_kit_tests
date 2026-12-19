#include <open.mp>

main() {}

public OnGameModeInit()
{
    AddPlayerClass(0, 0.0, 0.0, 3.0, 0.0);
    return 1;
}

public OnPlayerConnect(playerid)
{
    new name[MAX_PLAYER_NAME + 1];
    GetPlayerName(playerid, name);
    SendClientMessage(playerid, -1, "welcome %s npc=%d", name, IsPlayerNPC(playerid));
    return 1;
}

public OnPlayerSpawn(playerid)
{
    SendClientMessage(playerid, -1, "spawned");
    return 1;
}

public OnPlayerCommandText(playerid, cmdtext[])
{
    if (!strcmp(cmdtext, "/dialog"))
    {
        new body[3000];
        for (new i = 0; i < 2999; i++)
        {
            body[i] = 'a' + i % 26;
        }
        ShowPlayerDialog(playerid, 7, DIALOG_STYLE_INPUT, "Title \"q\"", body, "Yes", "No");
        return 1;
    }
    if (!strcmp(cmdtext, "/kick"))
    {
        Kick(playerid);
        return 1;
    }
    if (!strcmp(cmdtext, "/gmx"))
    {
        GameModeExit();
        return 1;
    }
    SendClientMessage(playerid, 0x11223344, "command [%s] %d", cmdtext, strlen(cmdtext));
    return 1;
}

public OnDialogResponse(playerid, dialogid, response, listitem, inputtext[])
{
    SendClientMessage(playerid, -1, "dialog %d %d %d [%s]", dialogid, response, listitem, inputtext);
    return 1;
}
