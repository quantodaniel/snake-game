"""
Multiplayer Snake Game - FastAPI Backend
Manages rooms, players, apples, and WebSocket communication.
Run with: uvicorn main:app --reload
"""

import asyncio
import json
import random
import string
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI()

# Predefined colors for player assignment
PLAYER_COLORS = ["red", "blue", "green", "purple", "orange", "cyan", "magenta", "gold"]

# Grid dimensions (must match frontend canvas cell size)
GRID_WIDTH = 30
GRID_HEIGHT = 30

# rooms = { "ROOM_CODE": { "players": {...}, "apples": [[x,y]], "connections": {...}, "winner": str|None } }
rooms: Dict[str, dict] = {}


def generate_room_code() -> str:
    """Generate a random 4-letter room code."""
    return "".join(random.choices(string.ascii_uppercase, k=4))


def get_available_color(room_code: str) -> Optional[str]:
    """Return first color not in use in the room."""
    used = set()
    room = rooms.get(room_code, {})
    for p in room.get("players", {}).values():
        used.add(p.get("color"))
    for c in PLAYER_COLORS:
        if c not in used:
            return c
    return None


def get_random_empty_cell(room_code: str) -> Optional[List[int]]:
    """Return a random [x, y] that is not occupied by snake or apple."""
    room = rooms.get(room_code, {})
    occupied = set()
    for p in room.get("players", {}).values():
        for seg in p.get("body", []):
            occupied.add((seg[0], seg[1]))
    for a in room.get("apples", []):
        occupied.add((a[0], a[1]))
    candidates = []
    for x in range(GRID_WIDTH):
        for y in range(GRID_HEIGHT):
            if (x, y) not in occupied:
                candidates.append([x, y])
    return random.choice(candidates) if candidates else None


async def spawn_apples_loop(room_code: str):
    """Background task: spawn a new apple every 3 seconds."""
    while room_code in rooms:
        await asyncio.sleep(3)
        if room_code not in rooms:
            break
        room = rooms[room_code]
        if room.get("winner"):
            break
        cell = get_random_empty_cell(room_code)
        if cell:
            room["apples"].append(cell)
            await broadcast_room_state(room_code)


async def broadcast_room_state(room_code: str):
    """Send current room state to all connected clients."""
    if room_code not in rooms:
        return
    room = rooms[room_code]
    connections = room.get("connections", {})
    payload = {
        "type": "state",
        "players": {
            name: {"body": p["body"], "color": p["color"], "score": p["score"]}
            for name, p in room["players"].items()
        },
        "apples": room["apples"],
        "winner": room.get("winner"),
    }
    msg = json.dumps(payload)
    for ws in list(connections.values()):
        try:
            await ws.send_text(msg)
        except Exception:
            pass


@app.get("/")
async def serve_index():
    """Serve the frontend."""
    return FileResponse(Path(__file__).parent / "index.html")


@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str):
    room_code = room_code.upper()
    await websocket.accept()

    # Create room if it doesn't exist
    if room_code not in rooms:
        rooms[room_code] = {
            "players": {},
            "apples": [],
            "connections": {},
            "winner": None,
            "spawn_task": None,
        }
        rooms[room_code]["spawn_task"] = asyncio.create_task(spawn_apples_loop(room_code))

    room = rooms[room_code]

    # Check for winner (game over)
    if room.get("winner"):
        await websocket.send_text(json.dumps({"type": "game_over", "winner": room["winner"]}))
        await websocket.close()
        return

    # Assign color
    color = get_available_color(room_code)
    if not color:
        await websocket.send_text(json.dumps({"type": "error", "message": "Room full"}))
        await websocket.close()
        return

    # Initial position (random)
    start_x = random.randint(5, GRID_WIDTH - 6)
    start_y = random.randint(5, GRID_HEIGHT - 6)
    room["players"][player_name] = {
        "body": [[start_x, start_y]],
        "color": color,
        "score": 0,
    }
    room["connections"][player_name] = websocket

    await broadcast_room_state(room_code)

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)

            if room.get("winner"):
                break

            if msg.get("type") == "tick":
                body = msg.get("body", [])
                if not body:
                    continue
                room["players"][player_name]["body"] = body

                # Check apple collision (head = body[0])
                head = body[0]
                apples = room["apples"]
                for i, apple in enumerate(apples):
                    if apple[0] == head[0] and apple[1] == head[1]:
                        apples.pop(i)
                        room["players"][player_name]["score"] += 1
                        break

                # Win condition: score/size >= 10
                if room["players"][player_name]["score"] >= 10:
                    room["winner"] = player_name
                    await broadcast_room_state(room_code)
                    break

                await broadcast_room_state(room_code)

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        room["connections"].pop(player_name, None)
        room["players"].pop(player_name, None)
        await broadcast_room_state(room_code)

        # Cleanup empty rooms
        if not room["connections"]:
            task = room.get("spawn_task")
            if task:
                task.cancel()
            del rooms[room_code]
