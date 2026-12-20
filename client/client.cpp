// Test client for an open.mp server on this computer. See README.md for the commands and events.
#include "main.h"
#include "RakNetworkFactory.h"
#include "RakClientInterface.h"
#include "BitStream.h"
#include "PacketEnumerations.h"
#include "StringCompressor.h"
#include <chrono>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

const int SLOTS = 64;
const int VERSION = 4057;

struct Slot
{
	RakClientInterface *client;
	std::string name;
} slots[SLOTS];

// RPC handlers don't say which client they belong to, so remember which one is being read.
int current;

static std::string input;
static bool inputOpen = true;
static std::mutex inputLock;

static long long now()
{
	using namespace std::chrono;
	return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

static void readInput()
{
	int c;
	std::string line;
	while ((c = getchar()) != EOF)
	{
		line += (char)c;
		if (c == '\n')
		{
			std::lock_guard<std::mutex> lock(inputLock);
			input += line;
			line.clear();
		}
	}
	std::lock_guard<std::mutex> lock(inputLock);
	inputOpen = false;
}

// Gets the next line of the input, if there is one. open is false after the last one.
static bool nextLine(std::string &line, bool &open)
{
	std::lock_guard<std::mutex> lock(inputLock);
	size_t end = input.find('\n');
	open = inputOpen || end != std::string::npos;
	if (end == std::string::npos)
		return false;
	line = input.substr(0, end);
	input.erase(0, end + 1);
	return true;
}

// Every player needs a serial number (gpci): a hexadecimal number that can be divided by 1001.
static std::string makeSerial()
{
	static std::mt19937 random(std::random_device{}() ^ (unsigned int)now());
	std::string serial;
	unsigned int carry = 0;
	for (int i = 0; i < 37 || carry; i++)
	{
		carry += i < 37 ? (random() % 15 + 1) * 1001 : 0;
		serial.insert(serial.begin(), "0123456789ABCDEF"[carry % 16]);
		carry /= 16;
	}
	return serial;
}

// The text is in the server's codepage: each byte becomes one character.
static std::string quote(const std::string &text)
{
	std::string out = "\"";
	char part[8];
	for (size_t i = 0; i < text.size(); i++)
	{
		unsigned char c = text[i];
		if (c < 32 || c > 126 || c == '"' || c == '\\')
		{
			sprintf(part, "\\u%04x", c);
			out += part;
		}
		else
			out += c;
	}
	return out + "\"";
}

static void event(int slot, const char *name, const std::string &fields = "")
{
	printf("{\"slot\": %d, \"event\": \"%s\"%s%s}\n", slot, name, fields.empty() ? "" : ", ", fields.c_str());
	fflush(stdout);
}

static std::string number(const char *key, long long value)
{
	char out[64];
	sprintf(out, "\"%s\": %lld", key, value);
	return out;
}

static std::string readText(RakNet::BitStream &data, unsigned int length)
{
	if (length > 8192 || (int)length * 8 > data.GetNumberOfUnreadBits())
		return "<bad length>";
	std::string text(length, '\0');
	if (length)
		data.Read(&text[0], length);
	return text;
}

static void onInitGame(RPCParameters *rpc)
{
	RakNet::BitStream data(rpc->input, (rpc->numberOfBitsOfData + 7) / 8, false);
	WORD player = 0;
	// The settings of the server come before the id: 8 yes or no, two floats and the number of classes.
	data.IgnoreBits(8 + 3 * 32);
	data.Read(player);
	event(current, "joined", number("player", player));
}

static void onRejected(RPCParameters *rpc)
{
	event(current, "rejected", number("reason", rpc->numberOfBitsOfData >= 8 ? rpc->input[0] : -1));
}

static void onRestart(RPCParameters *)
{
	event(current, "restart");
}

static void onMessage(RPCParameters *rpc)
{
	RakNet::BitStream data(rpc->input, (rpc->numberOfBitsOfData + 7) / 8, false);
	DWORD colour = 0, length = 0;
	data.Read(colour);
	data.Read(length);
	event(current, "message", number("colour", colour) + ", \"text\": " + quote(readText(data, length)));
}

static void onChat(RPCParameters *rpc)
{
	RakNet::BitStream data(rpc->input, (rpc->numberOfBitsOfData + 7) / 8, false);
	WORD player = 0;
	BYTE length = 0;
	data.Read(player);
	data.Read(length);
	event(current, "chat", number("player", player) + ", \"text\": " + quote(readText(data, length)));
}

static void onDialog(RPCParameters *rpc)
{
	RakNet::BitStream data(rpc->input, (rpc->numberOfBitsOfData + 7) / 8, false);
	WORD id = 0;
	BYTE style = 0, length = 0;
	static char body[8193];
	data.Read(id);
	data.Read(style);
	data.Read(length);
	std::string title = readText(data, length);
	data.Read(length);
	std::string button1 = readText(data, length);
	data.Read(length);
	std::string button2 = readText(data, length);
	body[0] = 0;
	stringCompressor->DecodeString(body, sizeof body, &data);
	event(current, "dialog", number("id", (short)id) + ", " + number("style", style) + ", \"title\": " + quote(title)
		+ ", \"button1\": " + quote(button1) + ", \"button2\": " + quote(button2) + ", \"body\": " + quote(body));
}

static void sendRpc(int slot, int *id, RakNet::BitStream &data)
{
	slots[slot].client->RPC(id, &data, HIGH_PRIORITY, RELIABLE_ORDERED, 0, false, UNASSIGNED_NETWORK_ID, 0);
}

static void answerAuth(int slot, Packet *packet)
{
	for (int i = 0; i < 512; i++)
	{
		if (!strcmp((char *)packet->data + 2, AuthKeyTable[i][0]))
		{
			RakNet::BitStream data;
			BYTE length = strlen(AuthKeyTable[i][1]);
			data.Write((BYTE)ID_AUTH_KEY);
			data.Write(length);
			data.Write(AuthKeyTable[i][1], length);
			slots[slot].client->Send(&data, SYSTEM_PRIORITY, RELIABLE, 0);
			return;
		}
	}
	event(slot, "error", "\"text\": \"unknown auth key\"");
}

static void answerAccepted(int slot, Packet *packet)
{
	RakNet::BitStream in(packet->data, packet->length, false), out;
	WORD player = 0;
	unsigned int challenge = 0;
	in.IgnoreBits(56);
	in.Read(player);
	in.Read(challenge);

	std::string serial = makeSerial();
	BYTE serialLength = serial.size(), nameLength = slots[slot].name.size();
	out.Write((int)VERSION);
	out.Write((BYTE)1);
	out.Write(nameLength);
	out.Write(slots[slot].name.c_str(), nameLength);
	out.Write((unsigned int)(challenge ^ VERSION));
	out.Write(serialLength);
	out.Write(serial.c_str(), serialLength);
	out.Write((BYTE)5);
	out.Write("0.3.7", 5);
	sendRpc(slot, &RPC_ClientJoin, out);
	event(slot, "accepted", number("player", player));
}

static void pump()
{
	for (int i = 0; i < SLOTS; i++)
	{
		Packet *packet;
		current = i;
		bool closed = false;
		while (slots[i].client && (packet = slots[i].client->Receive()))
		{
			switch (packet->data[0])
			{
				case ID_AUTH_KEY: answerAuth(i, packet); break;
				case ID_CONNECTION_REQUEST_ACCEPTED: answerAccepted(i, packet); break;
				case ID_DISCONNECTION_NOTIFICATION:
				case ID_CONNECTION_LOST:
				case ID_CONNECTION_ATTEMPT_FAILED:
				case ID_CONNECTION_BANNED:
				case ID_NO_FREE_INCOMING_CONNECTIONS:
				case ID_INVALID_PASSWORD:
					event(i, "closed", number("packet", packet->data[0]));
					closed = true;
			}
			slots[i].client->DeallocatePacket(packet);
			if (closed)
			{
				RakNetworkFactory::DestroyRakClientInterface(slots[i].client);
				slots[i].client = 0;
			}
		}
	}
}

static void leave(int slot, int milliseconds)
{
	if (!slots[slot].client)
		return;
	slots[slot].client->Disconnect(milliseconds);
	RakNetworkFactory::DestroyRakClientInterface(slots[slot].client);
	slots[slot].client = 0;
}

static void join(int slot, const std::string &name, int port)
{
	leave(slot, 0);
	RakClientInterface *client = RakNetworkFactory::GetRakClientInterface();
	slots[slot].client = client;
	slots[slot].name = name;
	client->SetMTUSize(576);
	client->SetPassword("");
	client->RegisterAsRemoteProcedureCall(&RPC_InitGame, onInitGame);
	client->RegisterAsRemoteProcedureCall(&RPC_ConnectionRejected, onRejected);
	client->RegisterAsRemoteProcedureCall(&RPC_GameModeRestart, onRestart);
	client->RegisterAsRemoteProcedureCall(&RPC_ClientMessage, onMessage);
	client->RegisterAsRemoteProcedureCall(&RPC_Chat, onChat);
	client->RegisterAsRemoteProcedureCall(&RPC_ScrDialogBox, onDialog);
	// Always this computer. Don't make this an option.
	if (!client->Connect("127.0.0.1", port, 0, 0, 5))
		event(slot, "error", "\"text\": \"connect failed\"");
}

// Sends where a player is, like the game does many times per second. One packet is enough for the server.
static void sendSync(int slot, BYTE id, const void *sync, int size)
{
	RakNet::BitStream data;
	data.Write(id);
	data.Write((const char *)sync, size);
	slots[slot].client->Send(&data, HIGH_PRIORITY, RELIABLE_ORDERED, 0);
}

#pragma pack(push, 1)
struct FootSync
{
	WORD leftRight, upDown, keys;
	float position[3], rotation[4];
	BYTE health, armour, weapon, action;
	float velocity[3], surfingOffset[3];
	WORD surfing;
	int animation;
};

struct DriverSync
{
	WORD vehicle, leftRight, upDown, keys;
	float rotation[4], position[3], velocity[3], vehicleHealth;
	BYTE health, armour, weapon, siren, landingGear;
	WORD trailer;
	float trainSpeed;
};

struct PassengerSync
{
	WORD vehicle;
	BYTE seat, weapon, health, armour;
	WORD leftRight, upDown, keys;
	float position[3];
};
#pragma pack(pop)

// Returns how long to wait before the next command, in milliseconds.
static int run(const std::string &line, int port)
{
	char verb[16] = "";
	int slot = 0, used = 0;
	if (sscanf(line.c_str(), "%15s %d%n", verb, &slot, &used) < 2)
	{
		if (!line.empty())
			event(-1, "error", "\"text\": \"unknown command\"");
		return 0;
	}
	std::string action = verb, rest = (size_t)used < line.size() ? line.substr(used + 1) : "";
	if (action == "wait")
		return slot;
	if (slot < 0 || slot >= SLOTS)
	{
		event(slot, "error", "\"text\": \"bad slot\"");
		return 0;
	}
	if (action == "join")
	{
		join(slot, rest.substr(0, 255), port);
		return 0;
	}
	if (!slots[slot].client)
	{
		event(slot, "error", "\"text\": \"not connected\"");
		return 0;
	}

	RakNet::BitStream data;
	if (action == "command")
	{
		data.Write((int)rest.size());
		data.Write(rest.data(), rest.size());
		sendRpc(slot, &RPC_ServerCommand, data);
	}
	else if (action == "chat")
	{
		data.Write((BYTE)rest.size());
		data.Write(rest.data(), (BYTE)rest.size());
		sendRpc(slot, &RPC_Chat, data);
	}
	else if (action == "dialog")
	{
		int id = 0, button = 0, item = 0, end = 0;
		if (sscanf(rest.c_str(), "%d %d %d%n", &id, &button, &item, &end) < 3)
		{
			event(slot, "error", "\"text\": \"dialog SLOT ID BUTTON ITEM [TEXT]\"");
			return 0;
		}
		std::string text = (size_t)end < rest.size() ? rest.substr(end + 1, 255) : "";
		data.Write((WORD)id);
		data.Write((BYTE)button);
		data.Write((WORD)item);
		data.Write((BYTE)text.size());
		data.Write(text.data(), text.size());
		sendRpc(slot, &RPC_DialogResponse, data);
	}
	else if (action == "spawn")
	{
		RakNet::BitStream empty1, empty2;
		data.Write((int)0);
		sendRpc(slot, &RPC_RequestClass, data);
		sendRpc(slot, &RPC_RequestSpawn, empty1);
		sendRpc(slot, &RPC_Spawn, empty2);
	}
	else if (action == "walk")
	{
		FootSync sync = {};
		sync.position[2] = 3.0f;
		sync.rotation[0] = 1.0f;
		sync.health = 100;
		sendSync(slot, ID_PLAYER_SYNC, &sync, sizeof sync);
	}
	else if (action == "ride")
	{
		int vehicle = 0, seat = 0;
		if (sscanf(rest.c_str(), "%d %d", &vehicle, &seat) < 2)
		{
			event(slot, "error", "\"text\": \"ride SLOT VEHICLE SEAT\"");
			return 0;
		}
		if (seat == 0)
		{
			DriverSync sync = {};
			sync.vehicle = vehicle;
			sync.rotation[0] = 1.0f;
			sync.position[2] = 3.0f;
			sync.vehicleHealth = 1000.0f;
			sync.health = 100;
			sendSync(slot, ID_VEHICLE_SYNC, &sync, sizeof sync);
		}
		else
		{
			PassengerSync sync = {};
			sync.vehicle = vehicle;
			sync.seat = seat;
			sync.position[2] = 3.0f;
			sync.health = 100;
			sendSync(slot, ID_PASSENGER_SYNC, &sync, sizeof sync);
		}
	}
	else if (action == "quit")
		leave(slot, 300);
	else if (action == "drop")
		leave(slot, 0);
	else
		event(slot, "error", "\"text\": \"unknown command\"");
	return 0;
}

int main(int count, char **arguments)
{
	int port = count == 2 ? atoi(arguments[1]) : 0;
	if (port < 1 || port > 65535)
	{
		fprintf(stderr, "Usage: %s <port>\n", arguments[0]);
		return 1;
	}
#ifdef _WIN32
	_setmode(0, _O_BINARY);
	_setmode(1, _O_BINARY);
#endif
	std::thread(readInput).detach();

	std::string line;
	bool open = true;
	long long next = 0;
	while (open)
	{
		pump();
		while (now() >= next && nextLine(line, open))
			next = now() + run(line, port);
		std::this_thread::sleep_for(std::chrono::milliseconds(5));
	}
	for (int i = 0; i < SLOTS; i++)
		leave(i, 100);
	return 0;
}
