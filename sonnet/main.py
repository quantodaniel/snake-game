from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import asyncio
import random
import string
from typing import Dict, List, Set
import json

app = FastAPI()

# Global state for all rooms
# Structure: { "ROOM_CODE": { "players": { "player_name": {...} }, "apples": [[x,y]], "winner": None } }
rooms: Dict[str, Dict] = {}

# Available colors for snake assignment
AVAILABLE_COLORS = [
    "red", "blue", "green", "purple", "orange",
    "pink", "yellow", "cyan", "magenta", "lime"
]

# Game constants
GRID_SIZE = 600
CELL_SIZE = 20
GRID_CELLS = GRID_SIZE // CELL_SIZE  # 30x30 grid
APPLE_SPAWN_INTERVAL = 3  # seconds


def generate_room_code() -> str:
    """Generate a random 4-letter room code."""
    return ''.join(random.choices(string.ascii_uppercase, k=4))


def get_random_empty_position(room_code: str) -> List[int]:
    """Get a random empty position on the grid for apple spawning."""
    room = rooms[room_code]
    occupied_positions = set()

    # Collect all occupied positions from snakes
    for player_data in room["players"].values():
        for segment in player_data["body"]:
            occupied_positions.add(tuple(segment))

    # Collect all apple positions
    for apple in room["apples"]:
        occupied_positions.add(tuple(apple))

    # Find an empty position
    max_attempts = 100
    for _ in range(max_attempts):
        x = random.randint(0, GRID_CELLS - 1)
        y = random.randint(0, GRID_CELLS - 1)
        if (x, y) not in occupied_positions:
            return [x, y]

    # Fallback: return any random position
    return [random.randint(0, GRID_CELLS - 1), random.randint(0, GRID_CELLS - 1)]


async def apple_spawner(room_code: str):
    """Background task that spawns apples every 3 seconds."""
    while room_code in rooms:
        await asyncio.sleep(APPLE_SPAWN_INTERVAL)

        if room_code in rooms and rooms[room_code]["winner"] is None:
            # Spawn a new apple
            new_apple = get_random_empty_position(room_code)
            rooms[room_code]["apples"].append(new_apple)

            # Broadcast the updated state to all players
            await broadcast_room_state(room_code)


async def broadcast_room_state(room_code: str):
    """Broadcast the current room state to all connected players."""
    if room_code not in rooms:
        return

    room = rooms[room_code]

    # Prepare the state message
    state = {
        "type": "state",
        "players": room["players"],
        "apples": room["apples"],
        "winner": room["winner"]
    }

    # Send to all connected websockets
    disconnected = []
    for player_name, websocket in room["connections"].items():
        try:
            await websocket.send_json(state)
        except:
            disconnected.append(player_name)

    # Clean up disconnected players
    for player_name in disconnected:
        await remove_player(room_code, player_name)


async def remove_player(room_code: str, player_name: str):
    """Remove a player from the room and free their color."""
    if room_code not in rooms:
        return

    room = rooms[room_code]

    # Remove player data
    if player_name in room["players"]:
        del room["players"][player_name]

    # Remove connection
    if player_name in room["connections"]:
        del room["connections"][player_name]

    # If room is empty, clean up the room and stop the spawner
    if len(room["players"]) == 0:
        del rooms[room_code]


def get_available_color(room_code: str) -> str:
    """Get an available color that's not currently in use in the room."""
    room = rooms[room_code]
    used_colors = {player["color"] for player in room["players"].values()}

    for color in AVAILABLE_COLORS:
        if color not in used_colors:
            return color

    # Fallback: return a random color if all are used
    return random.choice(AVAILABLE_COLORS)


@app.websocket("/ws/{room_code}/{player_name}")
async def websocket_endpoint(websocket: WebSocket, room_code: str, player_name: str):
    await websocket.accept()

    # Create room if it doesn't exist
    if room_code not in rooms:
        rooms[room_code] = {
            "players": {},
            "apples": [],
            "connections": {},
            "winner": None,
            "spawner_task": None
        }

        # Start the apple spawner for this room
        spawner_task = asyncio.create_task(apple_spawner(room_code))
        rooms[room_code]["spawner_task"] = spawner_task

        # Spawn initial apples
        for _ in range(3):
            rooms[room_code]["apples"].append(get_random_empty_position(room_code))

    # Check if player name is already taken
    if player_name in rooms[room_code]["players"]:
        await websocket.send_json({
            "type": "error",
            "message": "Player name already taken in this room"
        })
        await websocket.close()
        return

    # Assign color to player
    player_color = get_available_color(room_code)

    # Initialize player state
    rooms[room_code]["players"][player_name] = {
        "body": [[GRID_CELLS // 2, GRID_CELLS // 2]],  # Start in center
        "color": player_color,
        "score": 0
    }

    # Store the websocket connection
    rooms[room_code]["connections"][player_name] = websocket

    # Send initial state to the new player
    await websocket.send_json({
        "type": "init",
        "player_name": player_name,
        "color": player_color,
        "players": rooms[room_code]["players"],
        "apples": rooms[room_code]["apples"]
    })

    # Broadcast updated state to all players
    await broadcast_room_state(room_code)

    try:
        while True:
            # Receive player update
            data = await websocket.receive_json()

            if data["type"] == "update":
                # Update player's body position
                if player_name in rooms[room_code]["players"]:
                    rooms[room_code]["players"][player_name]["body"] = data["body"]

                    # Check if player ate an apple
                    head = data["body"][0]
                    apples = rooms[room_code]["apples"]

                    for apple in apples[:]:  # Iterate over a copy
                        if head[0] == apple[0] and head[1] == apple[1]:
                            # Remove apple
                            apples.remove(apple)
                            # Increase score
                            rooms[room_code]["players"][player_name]["score"] += 1

                            # Check win condition
                            if rooms[room_code]["players"][player_name]["score"] >= 10:
                                rooms[room_code]["winner"] = player_name

                            break

                    # Broadcast updated state
                    await broadcast_room_state(room_code)

    except WebSocketDisconnect:
        await remove_player(room_code, player_name)
        await broadcast_room_state(room_code)
    except Exception as e:
        print(f"Error: {e}")
        await remove_player(room_code, player_name)
        await broadcast_room_state(room_code)


@app.get("/")
async def get():
    """Serve the index.html file."""
    try:
        with open("index.html", "r") as f:
            return HTMLResponse(content=f.read())
    except FileNotFoundError:
        return HTMLResponse(content="<h1>index.html not found</h1>", status_code=404)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
