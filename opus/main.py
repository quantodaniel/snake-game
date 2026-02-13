"""
Multiplayer Snake Game — FastAPI WebSocket Backend
Run with: uvicorn main:app --reload
"""

import asyncio
import json
import random
import string
from typing import Dict, List, Set

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI()

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
GRID_SIZE = 30  # 600px canvas / 20px cell
AVAILABLE_COLORS: List[str] = [
    "red", "blue", "green", "purple", "orange",
    "cyan", "magenta", "yellow", "lime", "deeppink",
]
WIN_SCORE = 10
APPLE_SPAWN_INTERVAL = 3  # seconds

# ---------------------------------------------------------------------------
# Room state
# ---------------------------------------------------------------------------
rooms: Dict[str, dict] = {}
# rooms[code] = {
#   "players": { name: {"body": [[x,y],...], "color": str, "score": int} },
#   "connections": { name: WebSocket },
#   "apples": [[x,y], ...],
#   "used_colors": set(),
#   "game_over": False,
#   "winner": None,
#   "apple_task": asyncio.Task | None,
# }


def generate_room_code() -> str:
    """Generate a random 4-letter uppercase room code."""
    return "".join(random.choices(string.ascii_uppercase, k=4))


def get_free_color(used: Set[str]) -> str | None:
    """Return the first available color not currently in use."""
    for color in AVAILABLE_COLORS:
        if color not in used:
            return color
    return None


def random_position() -> List[int]:
    return [random.randint(0, GRID_SIZE - 1), random.randint(0, GRID_SIZE - 1)]


def build_room_state(room: dict) -> dict:
    """Build the JSON payload to broadcast to every client."""
    players = {}
    for name, data in room["players"].items():
        players[name] = {
            "body": data["body"],
            "color": data["color"],
            "score": data["score"],
        }
    return {
        "type": "state",
        "players": players,
        "apples": room["apples"],
    }


async def broadcast(room: dict, message: dict):
    """Send a JSON message to every connected client in a room."""
    payload = json.dumps(message)
    dead: List[str] = []
    for name, ws in room["connections"].items():
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(name)
    for name in dead:
        cleanup_player(room, name)


def cleanup_player(room: dict, name: str):
    """Remove a player from the room and free their color."""
    if name in room["players"]:
        color = room["players"][name]["color"]
        room["used_colors"].discard(color)
        del room["players"][name]
    room["connections"].pop(name, None)


async def apple_spawner(room_code: str):
    """Background task that spawns an apple every APPLE_SPAWN_INTERVAL seconds."""
    while room_code in rooms:
        room = rooms[room_code]
        if room["game_over"]:
            await asyncio.sleep(1)
            continue

        # Collect occupied cells
        occupied: Set[tuple] = set()
        for p in room["players"].values():
            for seg in p["body"]:
                occupied.add(tuple(seg))
        for a in room["apples"]:
            occupied.add(tuple(a))

        # Find a free cell (fallback to random if board is packed)
        pos = random_position()
        attempts = 0
        while tuple(pos) in occupied and attempts < 50:
            pos = random_position()
            attempts += 1

        room["apples"].append(pos)
        await broadcast(room, build_room_state(room))
        await asyncio.sleep(APPLE_SPAWN_INTERVAL)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/")
async def index():
    return FileResponse("index.html")


@app.get("/create_room")
async def create_room():
    code = generate_room_code()
    while code in rooms:
        code = generate_room_code()
    rooms[code] = {
        "players": {},
        "connections": {},
        "apples": [random_position()],
        "used_colors": set(),
        "game_over": False,
        "winner": None,
        "apple_task": None,
    }
    # Start apple spawner
    rooms[code]["apple_task"] = asyncio.create_task(apple_spawner(code))
    return {"room_code": code}


@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str):
    room_code = room_code.upper()

    # Validate room
    if room_code not in rooms:
        await websocket.close(code=4000, reason="Room does not exist")
        return

    room = rooms[room_code]

    # Validate name uniqueness
    if player_name in room["connections"]:
        await websocket.close(code=4001, reason="Name already taken")
        return

    # Assign color
    color = get_free_color(room["used_colors"])
    if color is None:
        await websocket.close(code=4002, reason="Room is full")
        return

    await websocket.accept()

    # Register player
    room["used_colors"].add(color)
    start_pos = random_position()
    room["players"][player_name] = {
        "body": [start_pos],
        "color": color,
        "score": 0,
    }
    room["connections"][player_name] = websocket

    # Send initial info to the new player
    await websocket.send_text(json.dumps({
        "type": "init",
        "color": color,
        "grid_size": GRID_SIZE,
    }))

    # Broadcast updated state to everyone
    await broadcast(room, build_room_state(room))

    # If game already over, notify the newcomer
    if room["game_over"]:
        await websocket.send_text(json.dumps({
            "type": "game_over",
            "winner": room["winner"],
        }))

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)

            if room["game_over"]:
                continue

            if msg.get("type") == "update":
                body = msg.get("body", [])
                if body:
                    room["players"][player_name]["body"] = body

                # Check apple consumption
                ate_apple = msg.get("ate_apple")
                if ate_apple is not None:
                    ax, ay = ate_apple
                    for i, apple in enumerate(room["apples"]):
                        if apple[0] == ax and apple[1] == ay:
                            room["apples"].pop(i)
                            room["players"][player_name]["score"] += 1
                            break

                    # Win check
                    if room["players"][player_name]["score"] >= WIN_SCORE:
                        room["game_over"] = True
                        room["winner"] = player_name
                        await broadcast(room, {
                            "type": "game_over",
                            "winner": player_name,
                        })

                # Broadcast state
                await broadcast(room, build_room_state(room))

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        cleanup_player(room, player_name)
        if room_code in rooms:
            if not room["connections"]:
                # Last player left — clean up the room
                if room["apple_task"]:
                    room["apple_task"].cancel()
                del rooms[room_code]
            else:
                await broadcast(room, build_room_state(room))
