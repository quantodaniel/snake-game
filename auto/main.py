"""
Multiplayer Snake Game - FastAPI backend with WebSockets.
Run with: uvicorn main:app --reload (from ./auto directory)
"""
import asyncio
import os
import json
import random
import string
from typing import Dict, List, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI()

# Predefined colors; server assigns first unused per room.
COLOR_LIST = ["red", "blue", "green", "purple", "orange", "cyan", "magenta", "gold", "lime", "coral"]

# Grid size (0..GRID_SIZE-1); apples and positions use this.
GRID_SIZE = 30
WIN_SCORE = 10

# rooms[room_code] = { "players": { name: { "body": [[x,y]], "color": str, "score": int } }, "apples": [[x,y]], "connections": [ws, ...], "task": asyncio.Task }
rooms: Dict[str, Dict[str, Any]] = {}


def random_room_code() -> str:
    return "".join(random.choices(string.ascii_uppercase, k=4))


def get_used_colors(room: Dict) -> set:
    return {p["color"] for p in room["players"].values()}


def assign_color(room: Dict) -> str:
    used = get_used_colors(room)
    for c in COLOR_LIST:
        if c not in used:
            return c
    return "gray"


def random_empty_cell(room: Dict) -> List[int]:
    """Pick a random cell that has no apple and no snake segment."""
    occupied = set()
    for pos in room["apples"]:
        occupied.add((pos[0], pos[1]))
    for p in room["players"].values():
        for seg in p["body"]:
            occupied.add((seg[0], seg[1]))
    while True:
        x = random.randint(0, GRID_SIZE - 1)
        y = random.randint(0, GRID_SIZE - 1)
        if (x, y) not in occupied:
            return [x, y]


async def apple_spawner(room_code: str):
    """Spawn a new apple in the room every 3 seconds."""
    while room_code in rooms:
        await asyncio.sleep(3)
        if room_code not in rooms:
            break
        room = rooms[room_code]
        room["apples"].append(random_empty_cell(room))
        await broadcast_room_state(room_code)


async def broadcast_room_state(room_code: str, game_over_winner: str = None):
    """Send full room state to all connected clients in the room."""
    if room_code not in rooms:
        return
    room = rooms[room_code]
    payload = {
        "players": {
            name: {"body": p["body"], "color": p["color"], "score": p["score"]}
            for name, p in room["players"].items()
        },
        "apples": room["apples"],
    }
    if game_over_winner is not None:
        payload["gameOver"] = {"winner": game_over_winner}
    msg = json.dumps(payload)
    dead = []
    for ws in room["connections"]:
        try:
            await ws.send_text(msg)
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in room["connections"]:
            room["connections"].remove(ws)


def cleanup_room(room_code: str):
    """Remove room if empty and cancel spawn task."""
    if room_code not in rooms:
        return
    room = rooms[room_code]
    if room["connections"] or room["players"]:
        return
    if "task" in room and room["task"] and not room["task"].done():
        room["task"].cancel()
    del rooms[room_code]


@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str):
    room_code = room_code.upper()
    await websocket.accept()

    # Create room if needed
    if room_code not in rooms:
        rooms[room_code] = {
            "players": {},
            "apples": [],
            "connections": [],
            "task": None,
        }
        rooms[room_code]["task"] = asyncio.create_task(apple_spawner(room_code))

    room = rooms[room_code]
    room["connections"].append(websocket)

    # Assign color (first unused)
    color = assign_color(room)
    # Initial body: center of grid
    cx, cy = GRID_SIZE // 2, GRID_SIZE // 2
    room["players"][player_name] = {
        "body": [[cx, cy]],
        "color": color,
        "score": 0,
    }

    await broadcast_room_state(room_code)

    try:
        while True:
            data = await websocket.receive_text()
            state = json.loads(data)
            body = state.get("body", [])
            if not body:
                continue
            room["players"][player_name]["body"] = body
            head = body[0]
            head_tuple = (head[0], head[1])

            # Check apple collision
            apples = room["apples"]
            for i, ap in enumerate(apples):
                if (ap[0], ap[1]) == head_tuple:
                    apples.pop(i)
                    room["players"][player_name]["score"] += 1
                    if room["players"][player_name]["score"] >= WIN_SCORE:
                        await broadcast_room_state(room_code, game_over_winner=player_name)
                        break
                    break
            else:
                await broadcast_room_state(room_code)
    except WebSocketDisconnect:
        pass
    finally:
        if room_code in rooms:
            room = rooms[room_code]
            room["connections"] = [c for c in room["connections"] if c != websocket]
            if player_name in room["players"]:
                del room["players"][player_name]
            await broadcast_room_state(room_code)
            cleanup_room(room_code)


# Directory of this file so index.html is found when run from project root
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


@app.get("/")
async def index():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


if __name__ == "__main__":
    import uvicorn
    # Run on port 3000 so opening http://localhost:3000 uses this server (page + WebSocket).
    uvicorn.run(app, host="0.0.0.0", port=3000)
