import asyncio
import random
import re
import string
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

app = FastAPI()

BASE_DIR = Path(__file__).parent

GRID_SIZE = 30  # 30x30 grid
CELL_SIZE = 20  # 600x600 canvas
TARGET_SCORE = 10
APPLE_SPAWN_SECONDS = 3

COLOR_POOL = [
    "red",
    "blue",
    "green",
    "purple",
    "orange",
    "teal",
    "gold",
    "pink",
    "brown",
    "magenta",
    "cyan",
    "lime",
]

rooms: Dict[str, dict] = {}


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "", name.strip().replace(" ", "_"))
    return cleaned[:20] if cleaned else "Player"


def ensure_unique_name(room: dict, desired: str) -> str:
    if desired not in room["players"]:
        return desired
    suffix = 2
    while f"{desired}_{suffix}" in room["players"]:
        suffix += 1
    return f"{desired}_{suffix}"


def pick_color(room: dict) -> str:
    used = {player["color"] for player in room["players"].values()}
    for color in COLOR_POOL:
        if color not in used:
            return color
    # Fallback: generate a unique HSL color
    while True:
        hue = random.randint(0, 359)
        color = f"hsl({hue}, 75%, 55%)"
        if color not in used:
            return color


def random_empty_cell(room: dict) -> Optional[Tuple[int, int]]:
    occupied = set()
    for apple in room["apples"]:
        occupied.add((apple[0], apple[1]))
    for player in room["players"].values():
        for segment in player.get("body", []):
            occupied.add((segment[0], segment[1]))

    total_cells = GRID_SIZE * GRID_SIZE
    if len(occupied) >= total_cells:
        return None

    for _ in range(50):
        x = random.randrange(GRID_SIZE)
        y = random.randrange(GRID_SIZE)
        if (x, y) not in occupied:
            return (x, y)

    # Fallback: build the empty list if random tries failed
    empties = [
        (x, y)
        for x in range(GRID_SIZE)
        for y in range(GRID_SIZE)
        if (x, y) not in occupied
    ]
    return random.choice(empties) if empties else None


def build_state(room_code: str, room: dict) -> dict:
    return {
        "type": "state",
        "room_code": room_code,
        "players": room["players"],
        "apples": room["apples"],
        "game_over": room["game_over"],
        "winner": room["winner"],
        "grid_size": GRID_SIZE,
        "cell_size": CELL_SIZE,
        "target_score": TARGET_SCORE,
    }


async def broadcast_state(room_code: str) -> None:
    room = rooms.get(room_code)
    if not room:
        return

    async with room["lock"]:
        state = build_state(room_code, room)
        connections = list(room["connections"].items())

    dead = []
    for name, ws in connections:
        try:
            await ws.send_json(state)
        except Exception:
            dead.append(name)

    if dead:
        async with room["lock"]:
            for name in dead:
                room["connections"].pop(name, None)
                room["players"].pop(name, None)


async def broadcast_game_over(room_code: str, winner: str) -> None:
    room = rooms.get(room_code)
    if not room:
        return

    async with room["lock"]:
        connections = list(room["connections"].values())

    payload = {"type": "game_over", "winner": winner}
    for ws in connections:
        try:
            await ws.send_json(payload)
        except Exception:
            pass


def create_room(room_code: str) -> dict:
    room = {
        "players": {},
        "apples": [],
        "connections": {},
        "lock": asyncio.Lock(),
        "task": None,
        "game_over": False,
        "winner": None,
    }
    rooms[room_code] = room
    room["task"] = asyncio.create_task(apple_spawner(room_code))
    return room


def get_room(room_code: str) -> dict:
    if room_code not in rooms:
        return create_room(room_code)
    return rooms[room_code]


async def apple_spawner(room_code: str) -> None:
    try:
        while True:
            await asyncio.sleep(APPLE_SPAWN_SECONDS)
            room = rooms.get(room_code)
            if not room:
                return

            async with room["lock"]:
                if not room["players"]:
                    return
                cell = random_empty_cell(room)
                if cell is None:
                    continue
                room["apples"].append([cell[0], cell[1]])

            await broadcast_state(room_code)
    except asyncio.CancelledError:
        return


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(BASE_DIR / "index.html")


@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str) -> None:
    await websocket.accept()

    room_code = room_code.upper()
    desired_name = sanitize_name(player_name)
    room = get_room(room_code)

    async with room["lock"]:
        actual_name = ensure_unique_name(room, desired_name)
        color = pick_color(room)
        room["players"][actual_name] = {"body": [], "color": color, "score": 0}
        room["connections"][actual_name] = websocket

    await websocket.send_json(
        {
            "type": "welcome",
            "assigned_name": actual_name,
            "color": color,
            "room_code": room_code,
            "grid_size": GRID_SIZE,
            "cell_size": CELL_SIZE,
            "target_score": TARGET_SCORE,
        }
    )

    await broadcast_state(room_code)

    try:
        while True:
            data = await websocket.receive_json()
            if not isinstance(data, dict):
                continue

            message_type = data.get("type")
            if message_type != "tick":
                continue

            body = data.get("body") or []
            head = data.get("head")
            ate = bool(data.get("ate"))
            triggered_game_over = False

            async with room["lock"]:
                player = room["players"].get(actual_name)
                if not player:
                    continue
                player["body"] = body

                if not head and body:
                    head = body[0]

                if head and room["apples"]:
                    eaten = [apple for apple in room["apples"] if apple == head]
                    if eaten:
                        room["apples"] = [
                            apple for apple in room["apples"] if apple != head
                        ]
                        player["score"] += len(eaten)

                        if player["score"] >= TARGET_SCORE and not room["game_over"]:
                            room["game_over"] = True
                            room["winner"] = actual_name
                            triggered_game_over = True

            await broadcast_state(room_code)

            if triggered_game_over:
                await broadcast_game_over(room_code, room["winner"])

    except WebSocketDisconnect:
        pass
    finally:
        async with room["lock"]:
            room["connections"].pop(actual_name, None)
            room["players"].pop(actual_name, None)
            is_empty = not room["players"]

        if is_empty:
            task = room.get("task")
            if task:
                task.cancel()
            rooms.pop(room_code, None)
        else:
            await broadcast_state(room_code)
