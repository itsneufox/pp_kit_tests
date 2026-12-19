// RakSAMP's files include the main.h of its own client. This one has only what they need.
#pragma once
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <winsock2.h>
#include <windows.h>
#else
#include <arpa/inet.h>
#include <stdint.h>
#include <unistd.h>
typedef uint32_t DWORD;
typedef uint16_t WORD;
typedef uint8_t BYTE;
typedef char TCHAR;
#endif
#include "SAMPRPC.h"
#include "samp_auth.h"
#include "samp_netencr.h"
